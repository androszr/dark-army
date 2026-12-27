import SwiftUI

/// The field a message is written in: Return sends, the microphone stands
/// where dictation can work. Step 7 replaces the inside, not the interface.
struct LookWriteBar: View {
    private let prompt: String
    private let text: Binding<String>
    private let mic: String?
    private let cancel: (() -> Void)?
    private let send: () -> Void
    @FocusState private var typing: Bool

    /// `mic` names the field for dictation; nil draws no microphone.
    init(prompt: String, text: Binding<String>, mic: String?,
         cancel: (() -> Void)?, send: @escaping () -> Void) {
        self.prompt = prompt
        self.text = text
        self.mic = mic
        self.cancel = cancel
        self.send = send
    }

    private var empty: Bool {
        text.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Size.group / 2, style: .continuous)
        VStack(alignment: .leading, spacing: 6) {
            if let cancel {
                HStack(spacing: 8) {
                    Text(prompt)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityAddTraits(.isHeader)
                    LookVerbButton(verb: LookVerb(id: "cancel", title: "Cancel",
                                                  role: .quiet, action: cancel))
                }
            }
            HStack(alignment: .bottom, spacing: 8) {
                TextField("", text: text,
                          prompt: Text(prompt).foregroundStyle(Look.muted), axis: .vertical)
                    .textFieldStyle(.plain)
                    .lineLimit(1...6)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .focused($typing)
                    .onSubmit { if !empty { send() } }
                    .padding(.vertical, 7)
                    .accessibilityLabel(prompt)
                if mic != nil {
                    DictateButton(focus: { typing = true })
                        .padding(.bottom, 4)
                }
                DecryptButton(action: send) {
                    Image(systemName: "arrow.up")
                        .lookFont(.body, .bold)
                        .foregroundStyle(empty ? Look.muted : Look.accentInk)
                        .frame(width: Look.Size.small, height: Look.Size.small)
                        .background(Circle().fill(empty ? Look.raised : Look.accent))
                        .accessibilityHidden(true)
                }
                .buttonStyle(LookBareStyle(shape: Circle()))
                .disabled(empty)
                .padding(.bottom, 3)
                .accessibilityLabel("Send")
            }
            .padding(.leading, 14)
            .padding(.trailing, 5)
            .frame(minHeight: Look.Size.group)
            .background(shape.fill(Look.raised))
            .lookFocusRing(shape, on: typing)
        }
    }
}
