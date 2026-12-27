import SwiftUI

/// The Devices page's words and folds. Every row it draws is
/// `SettingsMenuModel.deviceRows`'; this only says where each stands.
enum SettingsDeviceRules {
    static let phonePrefix = "submenu:device:"
    static let awayFold = "fold:away"

    static func fold(_ id: String) -> String { "fold:device:" + id }
    static func detailsFold(_ id: String) -> String { "fold:device-details:" + id }

    /// Facts for a repair, one press further in.
    static let detailPrefixes = ["info:device-id:", "info:device-away:", "info:device-socket:"]
    /// Said in the card's head, open or not.
    static let headPrefixes = ["info:device-home:", "info:device-lease:"]
    static let lockPrefix = "custom:lock-screen:"
    static let lockFactPrefix = "info:device-lock-screen:"
    private static let otherPrefixes = [
        phonePrefix, "info:device-grant:", "info:device-bot-read:", "info:device-bot-write:",
        "custom:away-days:", "custom:away-off:", "custom:bot-access:", "custom:bot-restart:",
        "custom:unpair:", lockPrefix, lockFactPrefix,
    ]

    static func isDetail(_ rowId: String) -> Bool { detailPrefixes.contains(where: rowId.hasPrefix) }

    /// The phone a row belongs to, or nil. The id ends at the next colon: a
    /// length or a position follows it on some rows.
    static func phone(rowId: String) -> String? {
        for prefix in detailPrefixes + headPrefixes + otherPrefixes where rowId.hasPrefix(prefix) {
            return rowId.dropFirst(prefix.count).split(separator: ":").first.map(String.init)
        }
        return nil
    }

    /// What has to be open for a jump to this row to land on it.
    static func folds(rowId: String) -> [String] {
        if let id = phone(rowId: rowId) {
            return isDetail(rowId) ? [fold(id), detailsFold(id)] : [fold(id)]
        }
        return SettingsHomes.home(rowId: rowId)?.heading == SettingsHomes.awayFromHome
            ? [awayFold] : []
    }

    /// "Seen 2 min ago · Away access until 14:00 · answers from the Lock
    /// Screen".
    static func facts(_ device: PairedDevice, devices: Devices, remoteOn: Bool,
                      now: Date = Date()) -> String {
        var out: [String] = []
        if device.lastSeen > 0 {
            out.append("Seen \(AskRules.waited(since: device.lastSeen, now: now.timeIntervalSince1970)) ago")
        }
        if devices.remoteStated {
            if let bot = device.botAccess {
                out += ["read", "write"].map {
                    "\($0) access \(SettingsMenuModel.botGrantWords(bot.grant($0), now: now))"
                }
            } else {
                out.append(SettingsMenuModel.leaseLine(device, remoteEnabled: remoteOn, now: now))
            }
        }
        if device.relay, device.lockScreenActions == true {
            out.append("answers from the Lock Screen")
        }
        return out.joined(separator: " · ")
    }

    /// How *Away from home* stands, on its closed fold.
    static func awayLine(_ devices: Devices, remoteOn: Bool) -> String {
        guard remoteOn else { return "away access off" }
        return ["away access on", devices.relayURL.isEmpty ? "no relay yet" : "relay set",
                awayProblem(devices, remoteOn: remoteOn) == nil ? "" : "not working"]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// Why the way in from outside does not work, or nil. Never a number: the
    /// status stands with each phone's connection details.
    static func awayProblem(_ devices: Devices, remoteOn: Bool) -> String? {
        guard remoteOn, devices.remoteStated, devices.relayHealth.stated else { return nil }
        let health = devices.relayHealth
        switch health.state {
        case "no-pass":
            return "No relay password is stored, so your phone cannot reach this Mac from away. "
                + "Add it under Relay address…"
        case "unconfigured":
            return "Your relay has no password set, so it lets nobody through."
        case "bad-address":
            return "The saved relay address cannot work. Fix it under Relay address…"
        case "failing":
            if health.status == 401 {
                return "The relay said no to this Mac's password. Copy it again under Relay address…"
            }
            return "The relay has not answered for "
                + "\(SettingsMenuModel.relativeSpan(health.failingFor)). Your phone cannot reach "
                + "this Mac from away."
        default:
            return nil
        }
    }

    /// Why there is no **Pair a device…**: only an open door offers it.
    static func pairingHint(lanAccess: Bool) -> String {
        lanAccess
            ? "Phone access is on but this Mac is not listening. Turn it off and on again to pair "
                + "a device."
            : "Turn on Phone access below to pair a device."
    }

    static let intro = "A paired phone can answer, start and merge. Pairing is the permission."

    /// A phone's own lines: a fact that names a choice heads it. Facts for a
    /// repair, the head's facts and the Lock Screen pair stand elsewhere.
    static func lines(_ entries: [SettingsEntry]) -> [SettingsLine] {
        let elsewhere = headPrefixes + [lockPrefix, lockFactPrefix]
        let lines = SettingsControls.lines(entries.filter { entry in
            !isDetail(entry.id) && !elsewhere.contains(where: entry.id.hasPrefix)
        })
        var out: [SettingsLine] = []
        for line in lines {
            if case .choices(nil, let run, let segmented) = line,
               case .entry(let fact)? = out.last, fact.row.kind == .info {
                out[out.count - 1] = .choices(heading: fact, entries: run, segmented: segmented)
            } else {
                out.append(line)
            }
        }
        return out
    }
}

/// Devices: pairing first, a card per phone, this Wi-Fi, and the way in from
/// away.
struct SettingsDevicesPage: View {
    let page: SettingsPage
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState
    @ObservedObject var client: DaemonClient

    static let pairRowId = "custom:pairDevice"

    private var devices: Devices { client.snapshot.devices }
    private var remoteOn: Bool {
        actions.toggleIsOn(action: "set_remote_access",
                           model: client.context.settings.remoteAccess)
    }
    private var problem: String? {
        SettingsDeviceRules.awayProblem(devices, remoteOn: remoteOn)
    }

    var body: some View {
        ForEach(page.groups) { group in
            let entries = group.entries.filter { !SettingsHomes.undrawn.contains($0.id) }
            switch group.title {
            case SettingsHomes.paired: paired(group.title, entries)
            case SettingsHomes.awayFromHome: away(group.title, entries)
            default: wifi(group.title, entries)
            }
        }
        // A broken link opens its fold, unless a jump asks for another row.
        .onChange(of: problem == nil, initial: true) { _, fine in
            if !fine, state.highlightedRowId == nil {
                state.openBlocks.insert(SettingsDeviceRules.awayFold)
            }
        }
    }

    // MARK: Paired

    private func paired(_ title: String, _ entries: [SettingsEntry]) -> some View {
        let split = SettingsPageView.splitBlocks(entries)
        let pair = split.loose.first { $0.id == Self.pairRowId }
        let loose = SettingsControls.lines(split.loose.filter { $0.id != Self.pairRowId })
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 16) {
                Text(pair == nil
                     ? SettingsDeviceRules.pairingHint(lanAccess: client.context.settings.lanAccess)
                     : SettingsDeviceRules.intro)
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if let pair, case .custom(let custom) = pair.row.kind {
                    LookVerbButton(verb: LookVerb(id: pair.id, title: pair.row.title,
                                                  symbol: "qrcode.viewfinder", role: .main) {
                        actions.handleCustom(custom)
                    })
                    .fixedSize()
                    .settingsMarked([pair.id], state: state)
                }
            }
            .padding(.horizontal, 6)
            refusal([Self.pairRowId])
            SettingsGroupHeading(title: title)
            if !loose.isEmpty { SettingsLinesCard(lines: loose, actions: actions, state: state) }
            ForEach(split.blocks, id: \.head.id) { block in
                phone(block)
            }
        }
    }

    @ViewBuilder
    private func refusal(_ ids: [String]) -> some View {
        if let words = ids.compactMap({ state.refusals[$0] }).first {
            LookRefused(words: words)
                .padding(.vertical, 8)
                .padding(.horizontal, 14)
        }
    }

    private func phone(_ block: SettingsPageView.Block) -> some View {
        let id = String(block.head.id.dropFirst(SettingsDeviceRules.phonePrefix.count))
        let key = SettingsDeviceRules.fold(id)
        let open = state.openBlocks.contains(key)
        let home = block.entries.first { $0.id.hasPrefix("info:device-home:") }
        let device = devices.devices.first { $0.id == id }
        return SettingsCard {
            Button { state.toggleBlock(key) } label: {
                HStack(spacing: 12) {
                    Image(systemName: device?.botAccess == nil ? "iphone" : "cpu")
                        .font(.system(size: 17, weight: .semibold))
                        .foregroundStyle(Look.accent)
                        .frame(width: 36, height: 36)
                        .background(RoundedRectangle(cornerRadius: Look.Radius.icon,
                                                     style: .continuous).fill(Look.raised))
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(block.head.row.title)
                            .lookFont(.body, .semibold)
                            .foregroundStyle(Look.text)
                        if let device {
                            Text(SettingsDeviceRules.facts(device, devices: devices,
                                                           remoteOn: remoteOn))
                                .foregroundStyle(Look.muted)
                        }
                        if let home {
                            Text(home.row.title).foregroundStyle(Look.warning)
                        }
                    }
                    .lookFont(.detail)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Image(systemName: open ? "chevron.down" : "chevron.right")
                        .foregroundStyle(Look.muted)
                        .accessibilityHidden(true)
                }
                .padding(.vertical, 12)
                .padding(.horizontal, 14)
            }
            .buttonStyle(LookBareStyle(shape: Rectangle()))
            .accessibilityValue(open ? "shown" : "hidden")
            .settingsMarked([block.head.id] + block.entries.map(\.id).filter { id in
                SettingsDeviceRules.headPrefixes.contains(where: id.hasPrefix)
            }, state: state)
            if open { rows(id, block.entries) }
        }
    }

    @ViewBuilder
    private func rows(_ id: String, _ entries: [SettingsEntry]) -> some View {
        let lines = SettingsDeviceRules.lines(entries)
        // Un-pair stays last, under the details.
        let last = lines.last.flatMap { $0.id.hasPrefix("custom:unpair:") ? $0 : nil }
        ForEach(last == nil ? lines : Array(lines.dropLast())) { line($0) }
        lockScreen(entries)
        let details = SettingsControls.lines(entries.filter { SettingsDeviceRules.isDetail($0.id) })
        if !details.isEmpty {
            let key = SettingsDeviceRules.detailsFold(id)
            SettingsHairline()
            foldButton(key, title: "Connection details", line: "")
                .padding(.horizontal, 4)
                .padding(.vertical, 6)
            if state.openBlocks.contains(key) {
                ForEach(details) { line($0) }
            }
        }
        if let last { line(last) }
    }

    @ViewBuilder
    private func line(_ line: SettingsLine) -> some View {
        SettingsHairline()
        SettingsLineView(line: line, actions: actions, state: state)
        refusal(line.entryIds)
    }

    /// Off and on are the same verb as before, drawn as the switch it is.
    @ViewBuilder
    private func lockScreen(_ entries: [SettingsEntry]) -> some View {
        if let entry = entries.first(where: { $0.id.hasPrefix(SettingsDeviceRules.lockPrefix) }),
           case .custom(.lockScreenActions(let deviceId, let wanted)) = entry.row.kind {
            let fact = entries.first { $0.id.hasPrefix(SettingsDeviceRules.lockFactPrefix) }
            SettingsHairline()
            SettingsRowShell(title: "Answer from the Lock Screen",
                             description: fact?.row.title ?? "") {
                Toggle("", isOn: Binding(
                    get: { state.lockScreenAsked[entry.id] ?? !wanted },
                    set: { actions.handleCustom(.lockScreenActions(deviceId: deviceId,
                                                                   enabled: $0)) }))
                    .clickable()
                    .labelsHidden()
                    .toggleStyle(.switch)
                    .tint(Look.accent.color(.dark, moreContrast: false))
                    .accessibilityLabel("Answer from the Lock Screen")
                    .disabled(state.lockScreenAsked[entry.id] != nil)
            }
            .stalePicture(client.link)
            .settingsMarked([entry.id] + (fact.map { [$0.id] } ?? []), state: state)
            refusal([entry.id])
        }
    }

    // MARK: On this Wi-Fi

    private func wifi(_ title: String, _ entries: [SettingsEntry]) -> some View {
        let lines = SettingsControls.lines(entries)
        // What is seen while the door is open stands under its own switch.
        let governed = Set(lines.map(\.id)).subtracting(["toggle:set_lan_access",
                                                         "info:lan-exposure"])
        return VStack(alignment: .leading, spacing: 8) {
            SettingsGroupHeading(title: title)
            SettingsLinesCard(lines: lines, actions: actions, state: state, indentIds: governed)
        }
    }

    // MARK: Away from home

    private func away(_ title: String, _ entries: [SettingsEntry]) -> some View {
        let split = SettingsPageView.splitBlocks(entries)
        let lines = SettingsControls.lines(split.loose)
        let lanOn = actions.toggleIsOn(action: "set_lan_access",
                                       model: client.context.settings.lanAccess)
        let key = SettingsDeviceRules.awayFold
        return VStack(alignment: .leading, spacing: 8) {
            foldButton(key, title: title,
                       line: " · " + SettingsDeviceRules.awayLine(devices, remoteOn: remoteOn))
            // A save whose sheet had already gone.
            refusal([RelayForm.rowId])
            if state.openBlocks.contains(key) {
                if let problem {
                    LookRefused(words: problem).padding(.horizontal, 14)
                }
                SettingsLinesCard(lines: lines, actions: actions, state: state,
                                  dimIds: lanOn ? [] : SettingsPageView.dependentLines(
                                      lines, master: "toggle:set_lan_access"))
                ForEach(split.blocks, id: \.head.id) { block in
                    SettingsGroupHeading(title: block.head.row.title)
                        .settingsMarked([block.head.id], state: state)
                    SettingsLinesCard(lines: SettingsControls.lines(block.entries),
                                      actions: actions, state: state)
                }
            }
        }
    }

    private func foldButton(_ key: String, title: String, line: String) -> some View {
        let open = state.openBlocks.contains(key)
        return Button { state.toggleBlock(key) } label: {
            HStack(spacing: 6) {
                Image(systemName: open ? "chevron.down" : "chevron.right")
                    .accessibilityHidden(true)
                Text(title)
                if !line.isEmpty {
                    Text(line).fontWeight(.regular)
                }
            }
        }
        .buttonStyle(.look(.quiet))
        .accessibilityValue(open ? "shown" : "hidden")
    }
}
