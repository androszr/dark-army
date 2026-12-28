import Foundation

/// One project's deploy remote as the menu bar stores it
/// (`deploy_remote_by_root`, docs/deploy.md): a git remote name or URL
/// (empty: the branch's own upstream) and `public`, `private` or `unset`.
/// The daemon cleans and resolves it; the settings rows only draw it.
struct DeployRemoteSetting: Equatable {
    var remote = ""
    var visibility = "unset"

    /// The stored table, entry by entry; anything malformed reads as unset.
    static func table(_ raw: [String: Any]) -> [String: DeployRemoteSetting] {
        var out: [String: DeployRemoteSetting] = [:]
        for (root, value) in raw {
            guard let entry = value as? [String: Any] else { continue }
            var row = DeployRemoteSetting()
            row.remote = entry["remote"] as? String ?? ""
            if let flag = entry["public"] as? Bool {
                row.visibility = flag ? "public" : "private"
            }
            out[root] = row
        }
        return out
    }

    /// Why a typed remote would not be kept, in words, or nil when it is
    /// usable (empty included: it clears the setting). The same shapes as
    /// the app's `deploys.clean_remote`: a remote name, a URL, an
    /// scp-style `user@host:path` or an absolute path; never an option.
    static func problem(_ typed: String) -> String? {
        if typed.isEmpty { return nil }
        if typed.count > 512 { return "That is longer than a remote can be." }
        if typed.hasPrefix("-") { return "A remote cannot begin with a dash." }
        if typed.unicodeScalars.contains(where: { $0.value < 33 || $0.value == 127 }) {
            return "A remote cannot hold spaces or control characters."
        }
        if holdsSecret(typed) {
            return "Leave out the name, password or token before the @: this "
                + "address is shown in Settings."
        }
        let shapes = [
            #"^[A-Za-z0-9][A-Za-z0-9._/-]{0,63}$"#,
            #"^(?i:https?|ssh|git|file)://\S+$"#,
            #"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:\S+$"#,
            #"^/\S*$"#,
        ]
        let fits = shapes.contains { typed.range(of: $0, options: .regularExpression) != nil }
        if !fits || typed.split(separator: "/").contains("..")
            || (typed.range(of: shapes[0], options: .regularExpression) != nil
                && typed.contains("..")) {
            return "Type a git remote name such as origin, or the remote's URL."
        }
        return nil
    }

    private static let userInfo = #"^((?i:https?)://)[^/?#]*@"#
    /// Any other address with a password; `ssh://git@host` has none.
    /// The name before the colon may itself hold an `@`.
    private static let password = #"^((?i:ssh|git|file)://[^/?#:]*):[^/?#]*@"#

    /// A web address with a name, a password or a token in it, or any other
    /// address with a password. The same rule as
    /// the app's `deploys.holds_secret`.
    static func holdsSecret(_ address: String) -> Bool {
        [userInfo, password].contains {
            address.range(of: $0, options: .regularExpression) != nil
        }
    }

    /// The address as it may be drawn: one an older build kept with a password
    /// goes on working, and is shown without it.
    static func shown(_ address: String) -> String {
        address.replacingOccurrences(of: userInfo, with: "$1", options: .regularExpression)
            .replacingOccurrences(of: password, with: "$1@", options: .regularExpression)
    }

    /// The Remote line on the project's Deploy page.
    var remoteLine: String {
        remote.isEmpty ? "Remote: the branch's own upstream"
            : "Remote: \(Self.shown(remote))"
    }
}
