import AppKit
import SwiftUI

/// "Checked by the assistant": what the agent ran itself before it closed the
/// card, drawn under the close note (`docs/agent-checks.md`). The markdown of
/// its `evidence.md`, then each screenshot it attached.
///
/// The text is untrusted, like the close note, and goes through the panel's
/// own `MarkdownText`. Each picture is read off disk in a detached task and
/// assigned on the main actor, so a slow disk never stalls the sheet; a file
/// that cannot be opened is drawn as its name and "could not be opened".
struct CardEvidenceView: View {
    let evidence: CardEvidence

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Checked by the assistant")
                .font(.system(size: 11, weight: .semibold))
            MarkdownText(source: evidence.text, base: 11)
                .equatable()
                .frame(maxWidth: .infinity, alignment: .leading)
            ForEach(evidence.pictures, id: \.path) { file in
                CardEvidencePicture(file: file)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// One attached picture, loaded off the main actor.
struct CardEvidencePicture: View {
    let file: CardEvidenceFile
    @State private var image: NSImage?
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            if let image {
                Image(nsImage: image)
                    .resizable()
                    .scaledToFit()
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityLabel("Screenshot \(file.name)")
                Text(file.name)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
            } else if failed {
                Text("\(file.name) could not be opened")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
            } else {
                Text(file.name)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
            }
        }
        .task(id: file.path) {
            let path = file.path
            let data = await Task.detached(priority: .utility) {
                try? Data(contentsOf: URL(fileURLWithPath: path))
            }.value
            if Task.isCancelled { return }
            if let data, let loaded = NSImage(data: data) {
                image = loaded
            } else {
                failed = true
            }
        }
    }
}
