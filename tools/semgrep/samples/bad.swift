// Planted mistakes, one for each Swift rule in ../rules.yml. Scanned by
// tools/semgrep_gate.py in every run; a rule silent here fails the scan.
// Never compiled.
import Foundation
import Security

func trustAnything(trust: SecTrust, completionHandler: (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
    completionHandler(.useCredential, URLCredential(trust: trust)) // MISTAKE
}

func trustAnythingAsync(trust: SecTrust) -> (URLSession.AuthChallengeDisposition, URLCredential?) {
    return (.useCredential, URLCredential(trust: trust)) // MISTAKE
}

func readableWhileLocked() -> [CFString: Any] {
    return [kSecAttrAccessible: kSecAttrAccessibleAlways] // MISTAKE
}

func secretInPreferences(value: String) {
    UserDefaults.standard.set(value, forKey: "authToken") // MISTAKE
}

func linkReachesProgram(components: URLComponents) {
    let words = components.queryItems
    let task = Process()
    task.arguments = ["-c", words] // MISTAKE
}
