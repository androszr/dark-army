// Safe look-alikes of bad.swift; a rule that fires here fails the scan.
// Scanned by tools/semgrep_gate.py in every run. Never compiled.
import Foundation
import Security

func checkTheCertificate(completionHandler: (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
    completionHandler(.performDefaultHandling, nil)
}

func readableWhenUnlocked() -> [CFString: Any] {
    return [kSecAttrAccessible: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]
}

func plainPreference(value: Bool) {
    UserDefaults.standard.set(value, forKey: "showsBoard")
}

func fixedArguments() {
    let task = Process()
    task.arguments = ["-c", "status"]
}
