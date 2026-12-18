import AppKit
import Carbon.HIToolbox

/// The talk key (`docs/comm-composer.md`, *Hold to talk from any app*): the
/// pure half — the combo, the recorder's acceptance rule, the Carbon
/// modifier mapping and the input-source clash — and, below it, the Carbon
/// registration that makes the key global.
///
/// Not `DictationKey`: that one is another app's recorded hotkey, which Dark
/// Army holds down on a person's behalf. This one is Dark Army's own.
enum TalkShortcut {
    /// What the menu bar stores as `talk_shortcut`: the Carbon virtual key
    /// code, the `NSEvent` modifier mask and the label the Settings row draws.
    struct Combo: Equatable {
        var keyCode: Int
        var modifiers: UInt
        var label: String

        /// Control-Option-Space, the default.
        static let standard = Combo(keyCode: 49, modifiers: 786_432, label: "⌃⌥Space")

        /// Tolerant decode of the pushed dictionary: an absent or malformed
        /// value is `nil`, so the caller keeps what it holds.
        init?(raw: Any?) {
            guard let dict = raw as? [String: Any],
                  let code = (dict["key_code"] as? NSNumber)?.intValue,
                  let mods = (dict["modifiers"] as? NSNumber)?.uintValue
            else { return nil }
            self.keyCode = code
            self.modifiers = mods & TalkShortcut.modifierMask
            self.label = dict["label"] as? String ?? ""
        }

        init(keyCode: Int, modifiers: UInt, label: String) {
            self.keyCode = keyCode
            self.modifiers = modifiers
            self.label = label
        }
    }

    /// The four device-independent modifier bits of an `NSEvent` mask.
    static let modifierMask: UInt =
        NSEvent.ModifierFlags([.shift, .control, .option, .command]).rawValue

    /// Modifier keys (and Caps Lock, Fn) cannot be the talk key itself.
    static let modifierKeyCodes: Set<Int> = [54, 55, 56, 57, 58, 59, 60, 61, 62, 63]

    /// The recorder takes a combo only with one real key and at least one
    /// modifier: a bare key would fire while somebody types.
    static func accepts(keyCode: Int, modifiers: UInt) -> Bool {
        guard !modifierKeyCodes.contains(keyCode) else { return false }
        guard (0...127).contains(keyCode) else { return false }
        return modifiers & modifierMask != 0
    }

    /// `NSEvent` modifier bits as Carbon's (`cmdKey` 256, `shiftKey` 512,
    /// `optionKey` 2048, `controlKey` 4096).
    static func carbonModifiers(_ modifiers: UInt) -> UInt32 {
        let flags = NSEvent.ModifierFlags(rawValue: modifiers)
        var out: UInt32 = 0
        if flags.contains(.command) { out |= 256 }
        if flags.contains(.shift) { out |= 512 }
        if flags.contains(.option) { out |= 2048 }
        if flags.contains(.control) { out |= 4096 }
        return out
    }

    /// Whether the Mac binds this combo to switching the input source
    /// (symbolic hotkeys 60, previous, and 61, next). `RegisterEventHotKey`
    /// can succeed while the system still eats the key, so the clash is read
    /// from the table and never inferred from the registration status.
    static func clash(symbolic: [String: Any], combo: Combo) -> Bool {
        for id in ["60", "61"] {
            guard let entry = symbolic[id] as? [String: Any],
                  let enabled = entry["enabled"] as? NSNumber, enabled.boolValue,
                  let value = entry["value"] as? [String: Any],
                  let parameters = value["parameters"] as? [Any], parameters.count >= 3,
                  let key = (parameters[1] as? NSNumber)?.intValue,
                  let mods = (parameters[2] as? NSNumber)?.uintValue
            else { continue }
            if key == combo.keyCode && mods & modifierMask == combo.modifiers & modifierMask {
                return true
            }
        }
        return false
    }

    /// The system's table, or empty when the domain is absent (no clash).
    static func symbolicHotKeys() -> [String: Any] {
        UserDefaults(suiteName: "com.apple.symbolichotkeys")?
            .dictionary(forKey: "AppleSymbolicHotKeys") ?? [:]
    }

    static func clashesNow(combo: Combo) -> Bool {
        clash(symbolic: symbolicHotKeys(), combo: combo)
    }

    /// Names for keys with no letter to draw.
    static let keyNames: [Int: String] = [
        49: "Space", 36: "↩", 76: "⌅", 48: "⇥", 51: "⌫", 117: "⌦",
        123: "←", 124: "→", 125: "↓", 126: "↑",
        115: "Home", 119: "End", 116: "PgUp", 121: "PgDn",
        122: "F1", 120: "F2", 99: "F3", 118: "F4", 96: "F5", 97: "F6",
        98: "F7", 100: "F8", 101: "F9", 109: "F10", 103: "F11", 111: "F12",
    ]

    /// The longest label the menu bar stores.
    static let maxLabel = 12

    /// The recorded combo's label: modifiers in ⌃⌥⇧⌘ order, then the key's
    /// name, its letter or digit, or `key<code>`. Never cut mid-word; the
    /// longest this makes (`⌃⌥⇧⌘Space`) fits `maxLabel`.
    static func label(keyCode: Int, modifiers: UInt, chars: String) -> String {
        let flags = NSEvent.ModifierFlags(rawValue: modifiers)
        var out = ""
        if flags.contains(.control) { out += "⌃" }
        if flags.contains(.option) { out += "⌥" }
        if flags.contains(.shift) { out += "⇧" }
        if flags.contains(.command) { out += "⌘" }
        if let name = keyNames[keyCode] {
            out += name
        } else if let first = chars.uppercased().first(where: { $0.isLetter || $0.isNumber }) {
            out.append(first)
        } else {
            out += "key\(keyCode)"
        }
        return out
    }

    /// The words for a combo another app already holds.
    static func existsLine(label: String) -> String {
        "Another app already uses \(label). Record another shortcut."
    }
}

// MARK: - Carbon registration

/// The global key: one `RegisterEventHotKey` for the talk combo, and a
/// one-shot Escape while the bubble is on screen. Pressed and released both
/// arrive on the main run loop.
@MainActor
final class TalkHotKey {
    static let shared = TalkHotKey()

    private static let signature: OSType = 0x42544C4B  // 'BTLK'
    private static let talkID: UInt32 = 1
    private static let escapeID: UInt32 = 2
    private static let escapeKeyCode: UInt32 = 53

    var onPress: (() -> Void)?
    var onRelease: (() -> Void)?
    var onEscape: (() -> Void)?

    /// The words for the last registration the system turned down; empty
    /// when the key is held. Surfaced as an info line in Settings.
    private(set) var registrationRefusal = ""
    private(set) var registeredCombo: TalkShortcut.Combo?
    private(set) var escapeRegistered = false

    private var talkRef: EventHotKeyRef?
    private var escapeRef: EventHotKeyRef?
    private var handlerRef: EventHandlerRef?

    /// Register `combo`, dropping any earlier one first. False (with
    /// `registrationRefusal` set) when the system said no.
    @discardableResult
    func register(combo: TalkShortcut.Combo) -> Bool {
        unregister()
        installHandlerOnce()
        var ref: EventHotKeyRef?
        let status = RegisterEventHotKey(
            UInt32(combo.keyCode), TalkShortcut.carbonModifiers(combo.modifiers),
            EventHotKeyID(signature: Self.signature, id: Self.talkID),
            GetApplicationEventTarget(), 0, &ref)
        guard status == noErr, let ref else {
            registrationRefusal = status == OSStatus(eventHotKeyExistsErr)
                ? TalkShortcut.existsLine(label: combo.label)
                : "Dark Army could not hold \(combo.label). Record another shortcut."
            return false
        }
        talkRef = ref
        registeredCombo = combo
        registrationRefusal = ""
        return true
    }

    func unregister() {
        if let talkRef { UnregisterEventHotKey(talkRef) }
        talkRef = nil
        registeredCombo = nil
        registrationRefusal = ""
    }

    /// Borrow Escape machine-wide while the bubble shows. Idempotent.
    func registerEscape() {
        guard !escapeRegistered else { return }
        installHandlerOnce()
        var ref: EventHotKeyRef?
        let status = RegisterEventHotKey(
            Self.escapeKeyCode, 0,
            EventHotKeyID(signature: Self.signature, id: Self.escapeID),
            GetApplicationEventTarget(), 0, &ref)
        if status == noErr, let ref {
            escapeRef = ref
            escapeRegistered = true
        }
    }

    /// Give Escape back. Every dismissal path calls this; a leaked
    /// registration would swallow Escape for the whole machine.
    func unregisterEscape() {
        if let escapeRef { UnregisterEventHotKey(escapeRef) }
        escapeRef = nil
        escapeRegistered = false
    }

    fileprivate func handle(id: UInt32, pressed: Bool) {
        if id == Self.talkID {
            if pressed { onPress?() } else { onRelease?() }
        } else if id == Self.escapeID, pressed {
            onEscape?()
        }
    }

    private func installHandlerOnce() {
        guard handlerRef == nil else { return }
        var specs = [
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard),
                          eventKind: UInt32(kEventHotKeyPressed)),
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard),
                          eventKind: UInt32(kEventHotKeyReleased)),
        ]
        var ref: EventHandlerRef?
        let status = InstallEventHandler(
            GetApplicationEventTarget(), talkHotKeyHandler,
            specs.count, &specs, nil, &ref)
        if status == noErr { handlerRef = ref }
    }
}

/// The C callback. Hotkey events are delivered on the main run loop, so it
/// enters the main actor by assertion rather than hopping.
private let talkHotKeyHandler: EventHandlerUPP = { _, event, _ in
    guard let event else { return OSStatus(eventNotHandledErr) }
    var id = EventHotKeyID()
    let status = GetEventParameter(
        event, EventParamName(kEventParamDirectObject),
        EventParamType(typeEventHotKeyID), nil,
        MemoryLayout<EventHotKeyID>.size, nil, &id)
    guard status == noErr, id.signature == 0x42544C4B else {
        return OSStatus(eventNotHandledErr)
    }
    let pressed = GetEventKind(event) == UInt32(kEventHotKeyPressed)
    MainActor.assumeIsolated {
        TalkHotKey.shared.handle(id: id.id, pressed: pressed)
    }
    return noErr
}
