// Planted mistakes, one for each Swift rule in ../rules.yml. Scanned by
// tools/semgrep_gate.py in every run; a rule silent here fails the scan.
// Never compiled.
import Foundation
import Security

func trustAnything(trust: SecTrust, completionHandler: (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
    completionHandler(.useCredential, URLCredential(trust: trust))
}

func readableWhileLocked() -> [CFString: Any] {
    return [kSecAttrAccessible: kSecAttrAccessibleAlways]
}

func secretInPreferences(value: String) {
    UserDefaults.standard.set(value, forKey: "authToken")
}

func linkReachesProgram(components: URLComponents) {
    let words = components.queryItems
    let task = Process()
    task.arguments = ["-c", words]
}
