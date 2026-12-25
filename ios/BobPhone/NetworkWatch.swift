import Foundation
import Network

/// The iPhone's own news about its network, on only while the app is in
/// front (`PhoneClient` starts and stops it). The only file that names the
/// system's path monitor. The gateway is compared in memory and never
/// written or logged.
enum NetworkWatch {
    @MainActor
    static func start(_ report: @escaping @MainActor (PathState) -> Void) -> (() -> Void) {
        let monitor = NWPathMonitor()
        monitor.pathUpdateHandler = { path in
            let state = state(of: path)
            Task { @MainActor in report(state) }
        }
        monitor.start(queue: DispatchQueue(label: "dark-army.network-watch"))
        return { monitor.cancel() }
    }

    private static func state(of path: NWPath) -> PathState {
        let link: PathState.Link
        if path.usesInterfaceType(.wifi) {
            link = .wifi
        } else if path.usesInterfaceType(.cellular) {
            link = .cellular
        } else if path.usesInterfaceType(.wiredEthernet) {
            link = .wired
        } else {
            link = .other
        }
        return PathState(usable: path.status == .satisfied, link: link,
                         gateway: path.gateways.map { "\($0)" }.joined(separator: ","))
    }
}
