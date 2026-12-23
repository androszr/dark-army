import Foundation

/// Which bundled picture belongs to which face slug: the one rule the app, the
/// widget and the notification extension share. Foundation only.
///
/// The Chief Agent's and Lead Agents' portraits live in the `brand` folder,
/// outside the cast tree (`tools/chief_portrait_bake.py`); every other slug is
/// a file in `portraits`. A target that draws a face must ship both folders
/// (`host/tests/test_staff_faces.py`).
enum FaceFile {
    /// Mirrors `identity.LEAD_FACES`, lowercased.
    static let leads = ["alpha", "bravo", "charlie", "delta"]

    /// The folder and file name for one lowercased slug. A slug with a slash,
    /// a dot or no letters names nothing; an unknown one names a file that is
    /// not there, so the caller draws what it draws for a missing picture.
    static func place(for slug: String) -> (folder: String, file: String)? {
        guard slug.contains(where: { $0.isLetter }),
              !slug.contains(where: { $0 == "/" || $0 == "\\" || $0 == "." })
        else { return nil }
        if slug == "chief" { return ("brand", "chief-agent.png") }
        if leads.contains(slug) { return ("brand", "lead-\(slug).png") }
        return ("portraits", "\(slug).png")
    }
}
