import AppKit
import SwiftUI
import WebKit
import UniformTypeIdentifiers

/// What the settings window hosts. The window is reused for the next open, so
/// a root left in it was built again on every live update, for nobody, from
/// the first opening until the app quit.
struct SettingsWindowDoor: View {
    let client: DaemonClient
    @ObservedObject var state: SettingsWindowState
    let actions: SettingsActions

    var body: some View {
        if state.isOpen {
            SettingsWindowRoot(client: client, state: state, actions: actions)
                .signalLook(client)
        } else {
            Color.clear.frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Look.canvas).ignoresSafeArea()
        }
    }
}

/// The settings window: a sidebar of nine sections beside the selected
/// section's page, or — while the search box has text — every section's hits.
/// Every row drawn is read off `SettingsMenuModel.rows`; `SettingsHomes` says
/// where each stands and adds none. The window is deliberately unscaled.
struct SettingsWindowRoot: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: SettingsWindowState
    let actions: SettingsActions

    var body: some View {
        let rows = actions.rows()
        let pages = SettingsHomes.pages(rows)
        let hits = SettingsSearch.hits(pages: pages, query: state.query)
        let proposals = client.snapshot.settingAsks.proposals.compactMap { proposal in
            SettingsLocator.hit(rowId: proposal.rowId, rows: rows)?.section
        }
        HStack(spacing: 0) {
            SettingsSidebar(state: state, version: client.context.settings.version,
                            security: client.snapshot.security, proposals: proposals)
                .frame(width: SettingsWindowMetrics.sidebarWidth)
            VStack(spacing: 0) {
                header(pages: pages)
                if state.isSearching {
                    SettingsResultsView(hits: hits, query: state.query, state: state)
                } else if let page = pages.first(where: { $0.id == state.section }) {
                    SettingProposalBar(client: client, state: state, actions: actions)
                    SettingsPageView(page: page, rows: rows, actions: actions, state: state)
                        .id(page.id.rawValue + (state.page ?? ""))
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .overlay(alignment: .bottom) { SettingsUndoToast(undo: state.undo,
                                                                   held: actions.accessLog.presses) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        // Under a sheet the page takes no press and no key.
        .disabled(state.sheet != nil)
        .accessibilityHidden(state.sheet != nil)
        .overlay {
            if case .relay(let openLive)? = state.sheet {
                RelaySheetView(form: actions.relayForm(openLive: openLive))
            } else if let sheet = state.sheet {
                SettingsSheetView(sheet: sheet, actions: actions).id(sheet.id)
            }
        }
        .onChange(of: state.sheet) { old, now in
            guard old != nil, now == nil else { return }
            DispatchQueue.main.async { state.returnToSearch() }
        }
        .background(Look.canvas)
        .ignoresSafeArea()
        .environment(\.settingsLink, client.link)
        .preferredColorScheme(.dark)
        // Temporary folders are measured when Advanced is shown or the window
        // is presented, and on a person's press — never on a timer.
        .onChange(of: state.section, initial: true) { _, section in
            if ScratchSpaceRules.shouldMeasure(section: section,
                                               measuring: state.scratchMeasuring) {
                actions.measureScratchSpace(fresh: false)
            }
        }
        .onChange(of: state.focusRequest) { _, _ in
            if ScratchSpaceRules.shouldMeasure(section: state.section,
                                               measuring: state.scratchMeasuring) {
                actions.measureScratchSpace(fresh: false)
            }
        }
        // What an open question or project page names may have moved or gone.
        .onReceive(client.objectWillChange) { _ in
            DispatchQueue.main.async {
                actions.reconcileAsk()
                actions.reconcilePage()
            }
        }
        .background(shortcuts(hits: hits))
    }

    private func header(pages: [SettingsPage]) -> some View {
        HStack(alignment: .center, spacing: 16) {
            VStack(alignment: .leading, spacing: 0) {
                Text(state.isSearching ? "Search" : state.section.title)
                    .lookFont(.headline)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                if !state.isSearching {
                    Text(state.section.subtitle)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            LookSearchField(prompt: "Search settings", text: $state.query,
                            tokens: .constant([]), focusRequest: state.focusRequest)
                .frame(width: 230)
                .onAppear { DispatchQueue.main.async { state.requestFocus() } }
            if !state.query.isEmpty {
                SettingsClearSearch { state.query = "" }
            }
        }
        .padding(.horizontal, SettingsWindowMetrics.pagePadding)
        .padding(.top, 14)
        .padding(.bottom, 12)
    }

    /// The window's own keys, on zero-size buttons — never the panel's main
    /// menu, which would make them app-wide.
    private func shortcuts(hits: [SettingsSearch.Hit]) -> some View {
        ZStack {
            // Escape: the sheet, the question, the page, the search, then the window.
            hidden { state.escape() }
                .keyboardShortcut(.cancelAction)
            // ⌘1…⌘9: the sections. They rest while a question or a sheet is open.
            ForEach(SettingsSectionID.allCases) { section in
                hidden { state.select(section: section) }
                    .keyboardShortcut(
                        KeyEquivalent(Character(String(section.keyDigit))),
                        modifiers: .command)
                    .disabled(state.ask != nil || state.sheet != nil)
            }
            if state.isSearching, state.ask == nil, state.sheet == nil, !hits.isEmpty {
                hidden { state.searchSelection = max(state.searchSelection - 1, 0) }
                    .keyboardShortcut(.upArrow, modifiers: [])
                hidden {
                    state.searchSelection = min(state.searchSelection + 1, hits.count - 1)
                }
                .keyboardShortcut(.downArrow, modifiers: [])
                hidden { state.jump(to: hits[min(state.searchSelection, hits.count - 1)]) }
                    .keyboardShortcut(.return, modifiers: [])
            }
        }
    }

    private func hidden(_ press: @escaping () -> Void) -> some View {
        Button("", action: press)
            .frame(width: 0, height: 0)
            .opacity(0)
            .accessibilityHidden(true)
    }
}

/// The bundled, offline design-system workshop. File access is limited to the
/// copied SwiftPM workshop directory. There is no script message handler and
/// no route from web content to DaemonClient.
struct SignalWorkshopMac: NSViewRepresentable {
    func makeCoordinator() -> Guard { Guard() }

    func makeNSView(context: Context) -> WKWebView {
        let web = WKWebView(frame: .zero)
        web.navigationDelegate = context.coordinator
        // Import JSON is an `<input type=file>`: on macOS it opens nothing
        // unless a UI delegate answers with a panel (review, 25 Sep 2026).
        web.uiDelegate = context.coordinator
        if let root = PanelResources.url(folder: "workshop", file: "index.html") {
            context.coordinator.root = root.deletingLastPathComponent().standardizedFileURL
            web.loadFileURL(root, allowingReadAccessTo: context.coordinator.root!)
        }
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {}

    final class Guard: NSObject, WKNavigationDelegate, WKUIDelegate {
        var root: URL?

        /// The workshop's Import JSON: one JSON file, never a folder. The
        /// page itself caps and validates what it reads.
        func webView(_ webView: WKWebView,
                     runOpenPanelWith parameters: WKOpenPanelParameters,
                     initiatedByFrame frame: WKFrameInfo,
                     completionHandler: @escaping ([URL]?) -> Void) {
            let panel = NSOpenPanel()
            panel.allowedContentTypes = [.json]
            panel.allowsMultipleSelection = false
            panel.canChooseDirectories = false
            panel.canChooseFiles = true
            panel.begin { response in
                completionHandler(response == .OK ? panel.urls : nil)
            }
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let root, let url = action.request.url,
                  action.targetFrame != nil,
                  url.isFileURL,
                  url.standardizedFileURL.path.hasPrefix(root.path + "/") else {
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
        }
    }
}
