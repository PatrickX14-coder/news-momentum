// News Momentum – Programmfenster, das den Bericht anzeigt (statt Browser).
import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let scheduled = CommandLine.arguments.contains("--scheduled")
    var running = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        web = WKWebView(frame: .zero)
        web.navigationDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1150, height: 820),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "News Momentum"
        window.minSize = NSSize(width: 700, height: 400)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("NewsMomentumMain")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        if Bundle.main.bundlePath.hasPrefix("/Volumes/") {
            showMessage("Bitte ziehe News Momentum zuerst in den Ordner <b>Programme</b> und öffne die App dort.")
            return
        }
        refresh()
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { self.checkForUpdates(silent: true) }
    }

    // MARK: - Updates: neuer Code von GitHub, gebaut direkt auf diesem Mac

    var currentVersion: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"
    }
    var updateRepo: String {
        Bundle.main.object(forInfoDictionaryKey: "NMUpdateRepo") as? String ?? ""
    }

    func isNewer(_ a: String, than b: String) -> Bool {
        let pa = a.split(separator: ".").map { Int($0) ?? 0 }
        let pb = b.split(separator: ".").map { Int($0) ?? 0 }
        for i in 0..<max(pa.count, pb.count) {
            let x = i < pa.count ? pa[i] : 0, y = i < pb.count ? pb[i] : 0
            if x != y { return x > y }
        }
        return false
    }

    func fetch(_ urlString: String, _ done: @escaping (Data?) -> Void) {
        guard let url = URL(string: urlString) else { done(nil); return }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
        req.setValue("NewsMomentum", forHTTPHeaderField: "User-Agent")
        URLSession.shared.dataTask(with: req) { data, resp, _ in
            let ok = (resp as? HTTPURLResponse)?.statusCode == 200
            done(ok ? data : nil)
        }.resume()
    }

    @objc func checkForUpdatesManually() { checkForUpdates(silent: false) }

    func checkForUpdates(silent: Bool) {
        guard !updateRepo.isEmpty else { return }
        let stamp = Int(Date().timeIntervalSince1970)
        fetch("https://raw.githubusercontent.com/\(updateRepo)/main/VERSION?t=\(stamp)") { data in
            let latest = data.flatMap { String(data: $0, encoding: .utf8) }?
                .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            self.fetch("https://api.github.com/repos/\(self.updateRepo)/commits/main") { cdata in
                var notes = ""
                if let cdata = cdata,
                   let json = try? JSONSerialization.jsonObject(with: cdata) as? [String: Any],
                   let commit = json["commit"] as? [String: Any],
                   let msg = commit["message"] as? String {
                    notes = msg.components(separatedBy: "\n")
                        .filter { !$0.hasPrefix("Co-Authored-By") && !$0.hasPrefix("Claude-Session") }
                        .joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
                }
                DispatchQueue.main.async { self.offerUpdate(latest: latest, notes: notes, silent: silent) }
            }
        }
    }

    func offerUpdate(latest: String, notes: String, silent: Bool) {
        let alert = NSAlert()
        if !latest.isEmpty, isNewer(latest, than: currentVersion) {
            alert.messageText = "Update auf Version \(latest) verfügbar"
            alert.informativeText = (notes.isEmpty ? "" : "Neu: " + String(notes.prefix(600)) + "\n\n")
                + "Installiert ist Version \(currentVersion). Das Update wird auf deinem Mac gebaut "
                + "(ca. 1–2 Minuten), danach startet die App neu."
            alert.addButton(withTitle: "Jetzt installieren")
            alert.addButton(withTitle: "Später")
            if alert.runModal() == .alertFirstButtonReturn { installUpdate() }
        } else if !silent {
            alert.messageText = latest.isEmpty ? "Update-Prüfung fehlgeschlagen" : "Kein Update verfügbar"
            alert.informativeText = latest.isEmpty
                ? "GitHub war nicht erreichbar. Bitte später erneut versuchen."
                : "Du hast die neueste Version (\(currentVersion))."
            alert.runModal()
        }
    }

    func installUpdate() {
        showMessage("Update wird geladen …")
        let src = URL(string: "https://codeload.github.com/\(updateRepo)/zip/refs/heads/main")!
        URLSession.shared.downloadTask(with: src) { tmp, resp, err in
            let fail: (String) -> Void = { msg in
                DispatchQueue.main.async {
                    self.showMessage(msg + "<br><small>Details: ~/Library/Logs/NewsMomentum-Update.log · erneut versuchen mit ⌘U</small>")
                }
            }
            guard let tmp = tmp, err == nil, (resp as? HTTPURLResponse)?.statusCode == 200 else {
                fail("Download fehlgeschlagen."); return
            }
            let fm = FileManager.default
            let work = fm.temporaryDirectory.appendingPathComponent("NewsMomentumUpdate-\(UUID().uuidString)")
            try? fm.createDirectory(at: work, withIntermediateDirectories: true)
            let zip = work.appendingPathComponent("source.zip")
            try? fm.moveItem(at: tmp, to: zip)
            DispatchQueue.main.async { self.showMessage("Update wird gebaut … (ca. 1–2 Minuten)") }

            let log = fm.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/NewsMomentum-Update.log").path
            let script = """
            set -e
            cd "\(work.path)"
            /usr/bin/ditto -x -k source.zip .
            SRC="$(find . -maxdepth 1 -type d -name '*-main' | head -1)"
            cd "$SRC"
            SKIP_DMG=1 /bin/bash ./build_dmg.sh
            mv "build/News Momentum.app" "\(work.path)/News Momentum.app"
            """
            let b = Process()
            b.executableURL = URL(fileURLWithPath: "/bin/bash")
            b.arguments = ["-c", "{\n" + script + "\n} >\"\(log)\" 2>&1"]
            do { try b.run() } catch { fail("Update konnte nicht gestartet werden."); return }
            b.waitUntilExit()
            let newApp = work.appendingPathComponent("News Momentum.app")
            guard b.terminationStatus == 0, fm.fileExists(atPath: newApp.path) else {
                fail("Das Update konnte nicht gebaut werden."); return
            }

            let target = Bundle.main.bundlePath
            let pid = ProcessInfo.processInfo.processIdentifier
            // Hilfsskript: wartet auf das Beenden, tauscht die App aus und startet sie neu
            let helper = """
            while kill -0 \(pid) 2>/dev/null; do sleep 0.3; done
            rm -rf "\(target).old"
            mv "\(target)" "\(target).old" && mv "\(newApp.path)" "\(target)" && rm -rf "\(target).old"
            [ -d "\(target)" ] || mv "\(target).old" "\(target)"
            open "\(target)"
            rm -rf "\(work.path)"
            """
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/bin/bash")
            p.arguments = ["-c", helper]
            try? p.run()
            DispatchQueue.main.async { NSApp.terminate(nil) }
        }.resume()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func showMessage(_ text: String) {
        let page = """
        <html><head><meta charset="utf-8"><style>
        body{font:15px -apple-system,sans-serif;display:flex;align-items:center;justify-content:center;
        height:90vh;color:#666;text-align:center;padding:0 40px}
        @media (prefers-color-scheme:dark){body{background:#1e1e1e;color:#aaa}}
        </style></head><body><div>\(text)</div></body></html>
        """
        web.loadHTMLString(page, baseURL: nil)
    }

    @objc func refresh() {
        if running { return }
        running = true
        showMessage("Nachrichten werden ausgewertet …<br><small>Das dauert meist 30–90 Sekunden.</small>")
        guard let script = Bundle.main.path(forResource: "run", ofType: "sh") else {
            showMessage("Programmdatei run.sh fehlt."); running = false; return
        }
        let args = [script] + (scheduled ? ["--scheduled"] : [])
        DispatchQueue.global(qos: .userInitiated).async {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/bin/bash")
            p.arguments = args
            let pipe = Pipe()
            p.standardOutput = pipe
            var ok = true
            do { try p.run() } catch { ok = false }
            var out = ""
            if ok {
                let data = pipe.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                out = String(data: data, encoding: .utf8) ?? ""
                ok = p.terminationStatus == 0
            }
            let path = out.split(separator: "\n").last
                .map { $0.trimmingCharacters(in: .whitespaces) } ?? ""
            DispatchQueue.main.async {
                self.running = false
                if ok, path.hasSuffix(".html"), FileManager.default.fileExists(atPath: path) {
                    let url = URL(fileURLWithPath: path)
                    self.web.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
                } else {
                    self.showMessage("Der Bericht konnte nicht erstellt werden.<br><small>Details: ~/Library/Logs/NewsMomentum.log · Neu laden mit ⌘R</small>")
                }
            }
        }
    }

    @objc func openReports() {
        let dir = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/NewsMomentum")
        NSWorkspace.shared.open(dir)
    }

    // Links aus dem Bericht im Standardbrowser öffnen, nicht im Fenster
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if action.navigationType == .linkActivated, let url = action.request.url,
           let scheme = url.scheme, scheme.hasPrefix("http") {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func buildMenu() {
        let main = NSMenu()

        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Neu laden", action: #selector(refresh), keyEquivalent: "r").target = self
        appMenu.addItem(withTitle: "Einstellungen und Berichte im Finder zeigen",
                        action: #selector(openReports), keyEquivalent: ",").target = self
        appMenu.addItem(withTitle: "Nach Updates suchen …",
                        action: #selector(checkForUpdatesManually), keyEquivalent: "u").target = self
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "Fenster schließen", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        appMenu.addItem(withTitle: "News Momentum beenden", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        let editItem = NSMenuItem()
        main.addItem(editItem)
        let edit = NSMenu(title: "Bearbeiten")
        edit.addItem(withTitle: "Kopieren", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Alles auswählen", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit

        NSApp.mainMenu = main
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
