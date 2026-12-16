import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import "../components"
import Kernwacht

// Startseite: Updates. Hero-Statuskarte, verständliche Gruppen mit freier
// Auswahl (Deine Apps · System & Sicherheit · Geräte-Firmware), Verlauf.
ColumnLayout {
    id: root
    spacing: 14

    signal toastRequested(string msg, bool isError)

    property var result: backend.updates.lastResult || null
    property string statusText: ""
    property string errorText: ""
    property string logText: ""
    property bool logVisible: false
    property bool checking: backend.updates.checking
    property bool systemExpanded: false
    property bool rebootDismissed: false
    property bool historyOpen: false
    property var historyEntries: []
    property real checkProgressFrac: 0.0
    property int installTotalSteps: 0
    property int installDoneSteps: 0
    property var selDnf: ({})
    property var selFp: ({})
    property var selFw: ({})
    property var selRuntime: ({})
    property var selTools: ({})
    property var selStandalone: ({})
    property var selAppImage: ({})

    readonly property bool busy: backend.installer.busy
    readonly property real activeProgress: {
        if (checking) return Math.max(0.12, checkProgressFrac)
        if (busy && installTotalSteps > 0) return Math.min(1.0, Math.max(0.08, installDoneSteps / installTotalSteps))
        return 0.0
    }

    // ---- abgeleitete Listen -------------------------------------------------
    readonly property var dnfItems: result && result.dnf ? root.toArr(result.dnf) : []
    readonly property var appDnfItems: root.dnfItems.filter(function (x) { return x.is_app })
    readonly property var systemDnfItems: root.dnfItems.filter(function (x) { return !x.is_app })
    readonly property var fpItems: result && result.flatpak ? root.toArr(result.flatpak) : []
    readonly property var runtimeItems: result && result.flatpak_runtimes ? root.toArr(result.flatpak_runtimes) : []
    readonly property var toolItems: result && result.tools ? root.toArr(result.tools) : []
    readonly property var standaloneItems: result && result.standalone ? root.toArr(result.standalone) : []
    readonly property var autoStandaloneItems: root.standaloneItems.filter(function (x) { return !x.manual })
    readonly property var manualStandaloneItems: root.standaloneItems.filter(function (x) { return !!x.manual })
    readonly property var appImageItems: result && result.appimages ? root.toArr(result.appimages) : []
    readonly property var skippedSources: result && result.skipped ? root.toArr(result.skipped) : []
    readonly property var fwItems: result && result.firmware ? root.toArr(result.firmware) : []
    readonly property int appsCount: root.fpItems.length + root.appDnfItems.length
    readonly property int securityCount: root.systemDnfItems.filter(function (x) { return x.security }).length
    readonly property int systemTotalSize: {
        var s = 0
        root.systemDnfItems.forEach(function (x) { if (x.size) s += x.size })
        return s
    }

    function toArr(x) {
        if (!x) return []
        if (Array.isArray(x)) return x
        var out = []
        for (var i = 0; i < x.length; i++) out.push(x[i])
        return out
    }

    function applyResult(res) {
        if (!res) return
        root.result = res
        root.errorText = ""
        root.rebootDismissed = false
        var d = {}
        if (res.dnf) root.toArr(res.dnf).forEach(function (x) { d[x.name] = true })
        root.selDnf = d
        var f = {}
        if (res.flatpak) root.toArr(res.flatpak).forEach(function (x) { f[x.scope + ":" + x.app_id] = true })
        root.selFp = f
        var w = {}
        if (res.firmware) root.toArr(res.firmware).forEach(function (x, i) { w[x.id || ("fw" + i)] = true })
        root.selFw = w
        var r = {}
        if (res.flatpak_runtimes) root.toArr(res.flatpak_runtimes).forEach(function (x, i) {
            r[x.id || (x.scope + ":" + x.ref)] = true
        })
        root.selRuntime = r
        var t = {}
        if (res.tools) root.toArr(res.tools).forEach(function (x, i) {
            t[x.id || (x.source + ":" + x.name)] = true
        })
        root.selTools = t
        var sa = {}
        if (res.standalone) root.toArr(res.standalone).forEach(function (x, i) {
            if (!x.manual) sa[root.standaloneKey(x, i)] = true
        })
        root.selStandalone = sa
        var ai = {}
        if (res.appimages) root.toArr(res.appimages).forEach(function (x, i) {
            if (!x.manual) ai[root.appImageKey(x, i)] = true
        })
        root.selAppImage = ai
    }

    function fmtBytes(bytes) {
        if (bytes === null || bytes === undefined || !bytes) return ""
        var n = bytes, units = ["B", "KB", "MB", "GB", "TB"]
        var i = 0
        while (n >= 1024 && i < units.length - 1) { n /= 1024; i++ }
        return (i === 0 ? n.toFixed(0) : n.toFixed(1).replace(".", ",")) + " " + units[i]
    }

    function fmtWhen(ts) {
        if (!ts) return ""
        var d = new Date(ts * 1000)
        var now = new Date()
        var sameDay = d.toDateString() === now.toDateString()
        var yesterday = new Date(now); yesterday.setDate(now.getDate() - 1)
        var prefix = sameDay ? "heute" : (d.toDateString() === yesterday.toDateString() ? "gestern" : "am " + d.toLocaleDateString(Qt.locale(), "d. MMMM"))
        var hh = ("0" + d.getHours()).slice(-2), mm = ("0" + d.getMinutes()).slice(-2)
        return "Zuletzt geprüft: " + prefix + ", " + hh + ":" + mm + " Uhr"
    }

    function totalSelected() {
        var n = Object.keys(selDnf).filter(function (k) { return selDnf[k] }).length
        n += Object.keys(selFp).filter(function (k) { return selFp[k] }).length
        n += Object.keys(selFw).filter(function (k) { return selFw[k] }).length
        n += Object.keys(selRuntime).filter(function (k) { return selRuntime[k] }).length
        n += Object.keys(selTools).filter(function (k) { return selTools[k] }).length
        n += Object.keys(selStandalone).filter(function (k) { return selStandalone[k] }).length
        n += Object.keys(selAppImage).filter(function (k) { return selAppImage[k] }).length
        return n
    }

    function allSelected() {
        return result && totalSelected() >= (result.total || 0)
    }

    function selectAll(on) {
        var d = {}
        root.dnfItems.forEach(function (x) { d[x.name] = on })
        root.selDnf = d
        var f = {}
        root.fpItems.forEach(function (x) { f[x.scope + ":" + x.app_id] = on })
        root.selFp = f
        var w = {}
        root.fwItems.forEach(function (x, i) { w[x.id || ("fw" + i)] = on })
        root.selFw = w
        var r = {}
        root.runtimeItems.forEach(function (x, i) {
            r[x.id || (x.scope + ":" + x.ref)] = on
        })
        root.selRuntime = r
        var t = {}
        root.toolItems.forEach(function (x, i) {
            t[x.id || (x.source + ":" + x.name)] = on
        })
        root.selTools = t
        var sa = {}
        root.autoStandaloneItems.forEach(function (x, i) {
            sa[root.standaloneKey(x, i)] = on
        })
        root.selStandalone = sa
        var ai = {}
        root.appImageItems.forEach(function (x, i) {
            if (!x.manual) ai[root.appImageKey(x, i)] = on
        })
        root.selAppImage = ai
    }

    function toggleDnf(name) {
        var o = Object.assign({}, selDnf); o[name] = !o[name]; selDnf = o
    }
    function toggleFp(key) {
        var o = Object.assign({}, selFp); o[key] = !o[key]; selFp = o
    }
    function toggleFw(key) {
        var o = Object.assign({}, selFw); o[key] = !o[key]; selFw = o
    }
    function runtimeKey(x, i) { return x.id || (x.scope + ":" + x.ref) }
    function toolKey(x, i) { return x.id || (x.source + ":" + x.name) }
    function toggleRuntime(key) {
        var o = Object.assign({}, selRuntime); o[key] = !o[key]; selRuntime = o
    }
    function toggleTool(key) {
        var o = Object.assign({}, selTools); o[key] = !o[key]; selTools = o
    }
    function standaloneKey(x, i) { return x.id || ("standalone:" + (x.app || x.name || i)) }
    function appImageKey(x, i) { return x.id || ("appimage:" + (x.path || i)) }
    function toggleAppImage(key) {
        var o = Object.assign({}, selAppImage); o[key] = !o[key]; selAppImage = o
    }
    function toggleStandalone(key) {
        var o = Object.assign({}, selStandalone); o[key] = !o[key]; selStandalone = o
    }
    function setGroupStandalone(items, on) {
        var o = Object.assign({}, selStandalone)
        items.forEach(function (x, i) { o[root.standaloneKey(x, i)] = on })
        selStandalone = o
    }
    function setGroupRuntime(items, on) {
        var o = Object.assign({}, selRuntime)
        items.forEach(function (x, i) { o[root.runtimeKey(x, i)] = on })
        selRuntime = o
    }
    function setGroupTools(items, on) {
        var o = Object.assign({}, selTools)
        items.forEach(function (x, i) { o[root.toolKey(x, i)] = on })
        selTools = o
    }
    function sourceLabel(source) {
        var map = { "npm": "npm", "cargo": "Cargo", "rustup": "rustup" }
        return map[source] || source
    }
    function setGroupDnf(items, on) {
        var o = Object.assign({}, selDnf)
        items.forEach(function (x) { o[x.name] = on })
        selDnf = o
    }
    function groupAllOn(items, getter) {
        if (!items.length) return false
        return items.every(function (x, i) { return getter(x, i) })
    }

    function install() {
        if (!result || busy || checking) return
        var sel = {
            dnf: Object.keys(selDnf).filter(function (k) { return selDnf[k] }),
            flatpak_user: Object.keys(selFp).filter(function (k) { return selFp[k] && k.indexOf("user:") === 0 })
                .map(function (k) { return k.slice(5) }),
            flatpak_system: Object.keys(selFp).filter(function (k) { return selFp[k] && k.indexOf("system:") === 0 })
                .map(function (k) { return k.slice(7) }),
            firmware: Object.keys(selFw).filter(function (k) { return selFw[k] })
        }
        // Neue Quellen: Laufzeiten und Benutzerwerkzeuge (jeweils nur die Auswahl)
        var runtimeSel = root.runtimeItems.filter(function (x, i) { return !!selRuntime[root.runtimeKey(x, i)] })
        sel.flatpak_runtime_user = runtimeSel.filter(function (x) { return (x.scope || "user") === "user" })
            .map(function (x) { return x.ref }).filter(function (x) { return x && x.length > 0 })
        sel.flatpak_runtime_system = runtimeSel.filter(function (x) { return x.scope === "system" })
            .map(function (x) { return x.ref }).filter(function (x) { return x && x.length > 0 })
        var toolSel = root.toolItems.filter(function (x, i) { return !!selTools[root.toolKey(x, i)] })
        sel.npm = toolSel.filter(function (x) { return x.source === "npm" }).map(function (x) { return x.name })
        sel.cargo = toolSel.filter(function (x) { return x.source === "cargo" }).map(function (x) { return x.name })
        sel.rustup = toolSel.filter(function (x) { return x.source === "rustup" }).map(function (x) { return x.name })
        var saSel = root.autoStandaloneItems.filter(function (x, i) { return !!selStandalone[root.standaloneKey(x, i)] })
        sel.standalone = saSel.map(function (x, i) { return root.standaloneKey(x, i) })
        var aiSel = root.appImageItems.filter(function (x, i) { return !x.manual && !!selAppImage[root.appImageKey(x, i)] })
        sel.appimages = aiSel.map(function (x, i) { return root.appImageKey(x, i) })
        // Firmware: IDs verwenden, Platzhalter (fw0 …) auf "alle bekannten IDs" auflösen
        if (sel.firmware.length > 0 && sel.firmware.every(function (k) { return k.indexOf("fw") === 0 })) {
            sel.firmware = root.fwItems.map(function (x) { return x.id || "" }).filter(function (x) { return x.length > 0 })
            if (sel.firmware.length === 0) sel.firmware = true
        }
        var plan = backend.updates.install_plan(result, sel)
        if (!plan || !plan.steps || !plan.steps.length) {
            toastRequested("Bitte wähle zuerst mindestens ein Update aus.", true)
            return
        }
        logText = ""
        installTotalSteps = plan.steps.length
        installDoneSteps = 0
        statusText = ""
        backend.installer.start_job(plan.steps, result, "updates")
    }

    function doCheck() {
        if (checking || busy) return
        errorText = ""
        checkProgressFrac = 0.15
        statusText = ""
        backend.updates.check_async(true)
    }

    Component.onCompleted: { if (result) applyResult(result) }

    // ------------------------------------------------------------ Signale
    Connections {
        target: backend.updates
        function onCheckingChanged(c) { root.checking = c }
        function onCheckDone(res) {
            root.checking = false
            root.checkProgressFrac = 1.0
            root.statusText = ""
            root.applyResult(res)
            if (res && res.errors && res.errors.length > 0)
                root.errorText = res.errors.join(" ")
        }
        function onCheckProgress(msg) {
            root.statusText = msg
            if (msg.indexOf("parallel") >= 0) root.checkProgressFrac = 0.18
            else if (msg.indexOf("Systempakete") >= 0) root.checkProgressFrac = 0.30
            else if (msg.indexOf("Flatpak") >= 0) root.checkProgressFrac = 0.45
            else if (msg.indexOf("Firmware") >= 0) root.checkProgressFrac = 0.58
            else if (msg.indexOf("Werkzeuge") >= 0) root.checkProgressFrac = 0.68
            else if (msg.indexOf("eigenständige") >= 0) root.checkProgressFrac = 0.80
            else if (msg.indexOf("AppImages") >= 0) root.checkProgressFrac = 0.92
        }
        function onCheckFailed(msg) {
            root.checking = false
            root.checkProgressFrac = 0.0
            root.statusText = ""
            root.errorText = msg && msg.length > 0 ? msg
                : "Die Suche ist fehlgeschlagen. Bitte prüfe deine Internetverbindung und versuche es erneut."
        }
    }

    Connections {
        target: backend.installer
        function onStepStarted(label) { root.statusText = label }
        function onStepResult(kind, ok) { root.installDoneSteps += 1 }
        function onLog(line) { root.logText += line + "\n" }
        function onAllDone(res) {
            if (!res || res.kind !== "updates") return
            var hasFail = res.failed && res.failed.length > 0
            root.statusText = hasFail
                ? "Einige Updates konnten nicht installiert werden. Details findest du unten."
                : (busy ? "" : "Fertig.")
            if (hasFail && root.logText.length === 0)
                root.logText = "Mindestens ein Schritt ist fehlgeschlagen. Bitte versuche es erneut."
        }
    }

    Connections {
        target: backend.history
        function onTimelineDone(entries) { root.historyEntries = root.toArr(entries) }
    }

    Controls.ScrollView {
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth
        Controls.ScrollBar.vertical.policy: Controls.ScrollBar.AsNeeded

        ColumnLayout {
            width: parent.width
            spacing: 14

            // ------------------------------------------------------------ Hero
            Card {
                glass: true
                Layout.fillWidth: true
                contentMargins: 22

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 18

                    // Status-Icon
                    Rectangle {
                        Layout.alignment: Qt.AlignTop
                        width: 54; height: 54; radius: 27
                        color: root.checking ? Qt.alpha(Theme.accent, 0.16)
                             : busy ? Qt.alpha(Theme.accent, 0.16)
                             : errorText.length > 0 ? Qt.alpha(Theme.danger, 0.14)
                             : (result && result.total > 0) ? Qt.alpha(Theme.accent, 0.16)
                             : Qt.alpha(Theme.ok, 0.15)
                        border.color: root.errorText.length > 0 ? Qt.alpha(Theme.danger, 0.45)
                            : Qt.alpha(Theme.accent, 0.22)
                        border.width: 1

                        Text {
                            anchors.centerIn: parent
                            text: root.checking || root.busy ? "⟳"
                                : root.errorText.length > 0 ? "!"
                                : (result && result.total > 0) ? String(result.total) : "✓"
                            font.family: Theme.fontFamily
                            font.pixelSize: (result && result.total > 0 && !root.checking && !root.busy) ? 20 : 24
                            font.weight: Font.Bold
                            color: root.errorText.length > 0 ? Theme.danger
                                : (result && result.total > 0) || root.checking || root.busy ? Theme.accent : Theme.ok
                        }
                        RotationAnimator on rotation {
                            running: root.checking || root.busy
                            from: 0; to: 360; duration: 1400; loops: Animation.Infinite
                            easing.type: Easing.Linear
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 5

                        Text {
                            text: root.checking ? "Suche nach Updates …"
                                : root.busy ? "Installiere Updates …"
                                : root.errorText.length > 0 ? "Suche fehlgeschlagen"
                                : result === null ? "Bereit zur Prüfung"
                                : result.total > 0
                                    ? result.total + (result.total === 1 ? " Update verfügbar" : " Updates verfügbar")
                                    : "Dein System ist aktuell"
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }

                        Text {
                            text: root.busy && statusText.length > 0 ? statusText
                                : root.checking && statusText.length > 0 ? statusText
                                : root.errorText.length > 0 ? root.errorText
                                : result && result.ts ? root.fmtWhen(result.ts)
                                : "Prüft Apps, Laufzeiten, Systempakete, Firmware und Werkzeuge."
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }

                        Text {
                            visible: result && result.total > 0 && !checking && !busy && errorText.length === 0
                            text: {
                                var parts = []
                                if (root.appsCount > 0) parts.push(root.appsCount + " Apps")
                                if (root.runtimeItems.length > 0) parts.push(root.runtimeItems.length + " Laufzeiten")
                                if (root.systemDnfItems.length > 0)
                                    parts.push(root.systemDnfItems.length + " Systempakete"
                                        + (root.securityCount > 0 ? " (" + root.securityCount + "× Sicherheit)" : ""))
                                if (root.toolItems.length > 0) parts.push(root.toolItems.length + " Werkzeuge")
                                if (root.fwItems.length > 0) parts.push(root.fwItems.length + " Geräte-Firmware")
                                if (root.autoStandaloneItems.length > 0) parts.push(root.autoStandaloneItems.length + " eigenständige Apps")
                                return parts.join(" · ")
                            }
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                        }

                        Text {
                            visible: !!(result && result.total > 0 && !checking && !busy && errorText.length === 0)
                            text: "Häkchen setzen und auswählen, was aktualisiert wird – nichts passiert ohne deine Auswahl. Systempakete fragen nach deinem Passwort, Apps und Werkzeuge werden in deinem Benutzerordner aktualisiert."
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }

                        Text {
                            visible: root.skippedSources.length > 0 && !checking && !busy
                            text: "Nicht gefunden und deshalb übersprungen: " + root.skippedSources.join(", ") + "."
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }

                        // Neustart-Hinweis
                        Rectangle {
                            visible: !!(result && result.reboot) && !root.rebootDismissed
                            Layout.fillWidth: true
                            Layout.topMargin: 6
                            implicitHeight: Math.max(44, rebootRow.implicitHeight + 18)
                            radius: Theme.radiusSmall
                            color: Qt.alpha(Theme.warn, 0.12)
                            border.color: Qt.alpha(Theme.warn, 0.45)
                            border.width: 1
                            RowLayout {
                                id: rebootRow
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 10
                                Text {
                                    Layout.fillWidth: true
                                    text: "Ein Neustart wird empfohlen, weil der Systemkern erneuert wurde."
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 12
                                    color: Theme.textPrimary
                                    wrapMode: Text.WordWrap
                                }
                                PillButton {
                                    text: "Jetzt neu starten"
                                    onClicked: restartConfirm.open()
                                }
                                PillButton {
                                    text: "Später"
                                    onClicked: root.rebootDismissed = true
                                }
                            }
                        }
                    }

                    ColumnLayout {
                        Layout.alignment: Qt.AlignTop
                        spacing: 8

                        PrimaryButton {
                            Layout.alignment: Qt.AlignRight
                            visible: !checking && !busy
                            text: root.errorText.length > 0 ? "Erneut versuchen"
                                : result && result.total > 0
                                    ? (root.totalSelected() < (result.total || 0) && root.totalSelected() > 0
                                        ? root.totalSelected() + " von " + result.total + " Updates installieren"
                                        : result.total + " Updates installieren")
                                    : "Nach Updates suchen"
                            enabled: errorText.length > 0 || !result || result.total === 0 || totalSelected() > 0
                            onClicked: {
                                if (errorText.length > 0 || !result || result.total === 0) root.doCheck()
                                else root.install()
                            }
                        }
                        PrimaryButton {
                            Layout.alignment: Qt.AlignRight
                            visible: checking || busy
                            text: busy ? "Installiere …" : "Suche läuft …"
                            enabled: false
                            busy: true
                        }
                        PillButton {
                            Layout.alignment: Qt.AlignRight
                            visible: !busy && !root.checking && result && result.total > 0
                            text: "Erneut suchen"
                            onClicked: root.doCheck()
                        }
                    }
                }

                // Fortschritt
                Rectangle {
                    visible: root.checking || root.busy
                    Layout.fillWidth: true
                    Layout.topMargin: 10
                    implicitHeight: 6
                    radius: 3
                    color: Theme.surfaceGrouped
                    clip: true
                    Rectangle {
                        height: parent.height
                        width: parent.width * root.activeProgress
                        radius: 3
                        color: Theme.accent
                        Behavior on width { NumberAnimation { duration: 260; easing.type: Theme.easingSpring } }
                    }
                }
                Text {
                    visible: root.busy && installTotalSteps > 0
                    Layout.fillWidth: true
                    text: statusText.length > 0 ? statusText + "  (" + Math.round(root.activeProgress * 100) + " %)"
                        : Math.round(root.activeProgress * 100) + " % abgeschlossen"
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    color: Theme.textSecondary
                }
            }

            // Auswahl-Link + Verlauf
            RowLayout {
                Layout.fillWidth: true
                visible: !!(result && result.total > 0 && !checking && !busy)
                spacing: 10
                Text {
                    visible: root.totalSelected() < (result ? result.total : 0)
                    text: "Alle auswählen"
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    font.weight: Font.Medium
                    color: Theme.accent
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.selectAll(true)
                    }
                }
                Text {
                    visible: root.totalSelected() > 0
                    text: "Auswahl aufheben"
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    color: Theme.textSecondary
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.selectAll(false)
                    }
                }
                Item { Layout.fillWidth: true }
                PillButton {
                    text: "Verlauf"
                    onClicked: {
                        root.historyEntries = []
                        backend.historyTimelineAsync()
                        historyDialog.open()
                    }
                }
            }

            // ------------------------------------------------------------ Deine Apps
            Card {
                visible: (root.fpItems.length + root.appDnfItems.length) > 0
                Layout.fillWidth: true

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    AppleCheckBox {
                        checked: root.groupAllOn(root.fpItems, function (x) { return !!root.selFp[x.scope + ":" + x.app_id] })
                            && root.groupAllOn(root.appDnfItems, function (x) { return !!root.selDnf[x.name] })
                        onToggled: (on) => {
                            root.fpItems.forEach(function (x) {
                                var o = Object.assign({}, root.selFp); o[x.scope + ":" + x.app_id] = on; root.selFp = o
                            })
                            root.setGroupDnf(root.appDnfItems, on)
                        }
                    }
                    Text {
                        text: "Deine Apps"
                        font.family: Theme.fontFamily
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: (root.fpItems.length + root.appDnfItems.length) + " Updates"
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }

                Repeater {
                    model: root.fpItems
                    delegate: RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 12
                        AppleCheckBox {
                            checked: !!root.selFp[modelData.scope + ":" + modelData.app_id]
                            onToggled: root.toggleFp(modelData.scope + ":" + modelData.app_id)
                        }
                        AppIcon {
                            iconName: modelData.app_id
                            label: modelData.name || modelData.app_id
                            iconSize: 38
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: modelData.name || modelData.app_id
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                font.weight: Font.Medium
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: (modelData.current && modelData.current.length > 0
                                    ? modelData.current + " → " + modelData.version
                                    : modelData.version)
                                    + (root.fmtBytes(parseInt(modelData.size)) ? " · " + root.fmtBytes(parseInt(modelData.size)) : "")
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                            }
                        }
                    }
                }

                Repeater {
                    model: root.appDnfItems
                    delegate: RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 12
                        AppleCheckBox {
                            checked: !!root.selDnf[modelData.name]
                            onToggled: root.toggleDnf(modelData.name)
                        }
                        AppIcon {
                            iconName: modelData.icon || ""
                            label: modelData.app_name || modelData.name
                            iconSize: 38
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: (modelData.app_name || modelData.name) + (modelData.security ? "  ·  Sicherheit" : "")
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                font.weight: Font.Medium
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: (modelData.current && modelData.current.length > 0
                                    ? String(modelData.current) + " → " + String(modelData.version).split("-")[0]
                                    : String(modelData.version).split("-")[0])
                                    + (root.fmtBytes(modelData.size) ? " · " + root.fmtBytes(modelData.size) + " Download" : "")
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Flatpak-Laufzeiten
            Card {
                visible: root.runtimeItems.length > 0
                Layout.fillWidth: true

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    AppleCheckBox {
                        checked: root.groupAllOn(root.runtimeItems, function (x, i) {
                            return !!root.selRuntime[root.runtimeKey(x, i)]
                        })
                        onToggled: (on) => root.setGroupRuntime(root.runtimeItems, on)
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Text {
                            text: "Flatpak-Laufzeiten"
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                        Text {
                            text: "Bausteine für Flatpak-Apps (z. B. Grafiktreiber und Designs). Sie werden oft automatisch mit Apps aktualisiert – hier kannst du sie einzeln auswählen."
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }
                    Text {
                        text: root.runtimeItems.length + (root.runtimeItems.length === 1 ? " Update" : " Updates")
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }

                Repeater {
                    model: root.runtimeItems
                    delegate: RowLayout {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        spacing: 10
                        AppleCheckBox {
                            checked: !!root.selRuntime[root.runtimeKey(modelData, index)]
                            onToggled: root.toggleRuntime(root.runtimeKey(modelData, index))
                        }
                        AppIcon {
                            iconName: modelData.app_id || modelData.ref || "application-x-addon"
                            label: modelData.name || modelData.app_id || modelData.ref
                            iconSize: 36
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: modelData.name || modelData.app_id || modelData.ref
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                font.weight: Font.Medium
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: (modelData.current && modelData.current.length > 0
                                    ? modelData.current + " → " + modelData.version
                                    : (modelData.version || modelData.ref))
                                    + (modelData.origin ? " · " + modelData.origin : "")
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                        Rectangle {
                            implicitWidth: scopeTxt.implicitWidth + 14
                            implicitHeight: 19
                            radius: 9
                            color: Theme.surfaceGrouped
                            Text {
                                id: scopeTxt
                                anchors.centerIn: parent
                                text: modelData.scope === "system" ? "Für alle Benutzer" : "Nur für dich"
                                font.family: Theme.fontFamily
                                font.pixelSize: 10
                                color: Theme.textSecondary
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Werkzeuge & Entwicklung
            Card {
                visible: root.toolItems.length > 0
                Layout.fillWidth: true

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    AppleCheckBox {
                        checked: root.groupAllOn(root.toolItems, function (x, i) {
                            return !!root.selTools[root.toolKey(x, i)]
                        })
                        onToggled: (on) => root.setGroupTools(root.toolItems, on)
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Text {
                            text: "Werkzeuge & Entwicklung"
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                        Text {
                            text: "Global installierte Werkzeuge für npm, Cargo und rustup. Sie werden ohne Administratorpasswort in deinem Benutzerordner aktualisiert."
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }
                    Text {
                        text: root.toolItems.length + (root.toolItems.length === 1 ? " Update" : " Updates")
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }

                Repeater {
                    model: root.toolItems
                    delegate: RowLayout {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        spacing: 10
                        AppleCheckBox {
                            checked: !!root.selTools[root.toolKey(modelData, index)]
                            onToggled: root.toggleTool(root.toolKey(modelData, index))
                        }
                        AppIcon {
                            iconName: modelData.icon || (modelData.source === "npm" ? "package-x-generic" : "text-x-rust")
                            label: modelData.name
                            iconSize: 36
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: modelData.name
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                font.weight: Font.Medium
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: (modelData.current && modelData.current.length > 0
                                    ? modelData.current + " → " + modelData.version
                                    : modelData.version)
                                    + (modelData.needs_root ? " · Administratorrechte nötig" : " · kein Passwort nötig")
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                        Rectangle {
                            implicitWidth: toolSrcTxt.implicitWidth + 14
                            implicitHeight: 19
                            radius: 9
                            color: Qt.alpha(Theme.accent, 0.14)
                            Text {
                                id: toolSrcTxt
                                anchors.centerIn: parent
                                text: root.sourceLabel(modelData.source)
                                font.family: Theme.fontFamily
                                font.pixelSize: 10
                                font.weight: Font.DemiBold
                                color: Theme.accent
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Eigenständige Apps
            Card {
                visible: root.standaloneItems.length > 0
                Layout.fillWidth: true

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    AppleCheckBox {
                        visible: root.autoStandaloneItems.length > 0
                        checked: root.groupAllOn(root.autoStandaloneItems, function (x, i) {
                            return !!root.selStandalone[root.standaloneKey(x, i)]
                        })
                        onToggled: (on) => root.setGroupStandalone(root.autoStandaloneItems, on)
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Text {
                            text: "Eigenständige Apps"
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                        Text {
                            text: "Programme außerhalb von Fedora und Flatpak (z. B. Google Antigravity und OpenWhispr). "
                                + "Kernwacht lädt die offizielle neue Fassung, prüft sie und installiert sie selbst – "
                                + "bei Bedarf mit Administratorrechten über den gesicherten Helfer."
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }
                    Text {
                        text: root.autoStandaloneItems.length + (root.autoStandaloneItems.length === 1 ? " Update" : " Updates")
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }

                Repeater {
                    model: root.autoStandaloneItems
                    delegate: RowLayout {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        spacing: 10
                        AppleCheckBox {
                            checked: !!root.selStandalone[root.standaloneKey(modelData, index)]
                            onToggled: root.toggleStandalone(root.standaloneKey(modelData, index))
                        }
                        AppIcon {
                            iconName: modelData.icon || "application-x-executable"
                            label: modelData.name || modelData.app || "App"
                            iconSize: 36
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: modelData.name || modelData.app || "Eigenständige App"
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                font.weight: Font.Medium
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: (modelData.current && modelData.current.length > 0
                                    ? modelData.current + " → " + modelData.version
                                    : modelData.version)
                                    + " · kein Passwort nötig"
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                    }
                }

                Repeater {
                    model: root.manualStandaloneItems
                    delegate: ColumnLayout {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        spacing: 2
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10
                            AppIcon {
                                iconName: modelData.icon || "application-x-executable"
                                label: modelData.name || modelData.app || "App"
                                iconSize: 36
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 1
                                Text {
                                    text: modelData.name || modelData.app || "Eigenständige App"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    font.weight: Font.Medium
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Text {
                                    text: (modelData.current && modelData.current.length > 0
                                        ? modelData.current + " → " + modelData.version
                                        : modelData.version)
                                        + " · bitte selbst aktualisieren"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }
                            Rectangle {
                                implicitWidth: manualStandaloneTxt.implicitWidth + 14
                                implicitHeight: 19
                                radius: 9
                                color: Qt.alpha(Theme.warn, 0.16)
                                Text {
                                    id: manualStandaloneTxt
                                    anchors.centerIn: parent
                                    text: modelData.manual ? "Manuell" : "Automatisch"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: Theme.warn
                                }
                            }
                        }
                        Text {
                            visible: (modelData.hint || "").length > 0
                            text: "So geht’s: " + (modelData.hint || "")
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                            Layout.leftMargin: 46
                        }
                        Text {
                            visible: (modelData.url || "").length > 0
                            text: "Hersteller-Seite öffnen"
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            font.weight: Font.Medium
                            color: Theme.accent
                            Layout.leftMargin: 46
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: Qt.openUrlExternally(modelData.url)
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ System & Sicherheit
            Card {
                visible: root.systemDnfItems.length > 0
                Layout.fillWidth: true

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    AppleCheckBox {
                        checked: root.groupAllOn(root.systemDnfItems, function (x) { return !!root.selDnf[x.name] })
                        onToggled: (on) => root.setGroupDnf(root.systemDnfItems, on)
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Text {
                            text: "System & Sicherheit"
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                        Text {
                            text: root.systemDnfItems.length + " Systempakete"
                                + (root.securityCount > 0 ? " · davon " + root.securityCount + " Sicherheit" : "")
                                + (root.systemTotalSize > 0 ? " · " + root.fmtBytes(root.systemTotalSize) + " Download" : "")
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                        }
                    }
                    PillButton {
                        text: root.systemExpanded ? "Weniger anzeigen" : root.systemDnfItems.length + " Systempakete anzeigen"
                        onClicked: root.systemExpanded = !root.systemExpanded
                    }
                }

                Item {
                    Layout.fillWidth: true
                    implicitHeight: root.systemExpanded ? systemList.implicitHeight : 0
                    clip: true
                    Behavior on implicitHeight { NumberAnimation { duration: Theme.animMs; easing.type: Theme.easingSpring } }

                    ColumnLayout {
                        id: systemList
                        width: parent.width
                        spacing: 4

                        Repeater {
                            model: root.systemExpanded ? root.systemDnfItems : []
                            delegate: RowLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 10
                                AppleCheckBox {
                                    checked: !!root.selDnf[modelData.name]
                                    onToggled: root.toggleDnf(modelData.name)
                                }
                                Text {
                                    text: modelData.name
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 13
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Rectangle {
                                    visible: !!modelData.security
                                    implicitWidth: secTxt.implicitWidth + 14
                                    implicitHeight: 19
                                    radius: 9
                                    color: Qt.alpha(Theme.ok, 0.16)
                                    Text {
                                        id: secTxt
                                        anchors.centerIn: parent
                                        text: "Sicherheit"
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 10
                                        font.weight: Font.DemiBold
                                        color: Theme.ok
                                    }
                                }
                                Text {
                                    text: String(modelData.version).split("-")[0]
                                        + (root.fmtBytes(modelData.size) ? " · " + root.fmtBytes(modelData.size) : "")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                }
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Geräte-Firmware
            Card {
                visible: root.fwItems.length > 0
                Layout.fillWidth: true
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    AppleCheckBox {
                        checked: root.groupAllOn(root.fwItems, function (x, i) { return !!root.selFw[x.id || ("fw" + i)] })
                        onToggled: (on) => {
                            var o = {}
                            root.fwItems.forEach(function (x, i) { o[x.id || ("fw" + i)] = on })
                            root.selFw = o
                        }
                    }
                    Text {
                        text: "Geräte-Firmware"
                        font.family: Theme.fontFamily
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: root.fwItems.length + (root.fwItems.length === 1 ? " Update" : " Updates")
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }
                Repeater {
                    model: root.fwItems
                    delegate: RowLayout {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        spacing: 10
                        AppleCheckBox {
                            checked: !!root.selFw[modelData.id || ("fw" + index)]
                            onToggled: root.toggleFw(modelData.id || ("fw" + index))
                        }
                        AppIcon {
                            iconName: "drive-harddisk"
                            label: modelData.name
                            iconSize: 34
                        }
                        Text {
                            text: modelData.name + ": " + (modelData.current && modelData.current.length > 0 ? modelData.current + " → " : "") + (modelData.release || "")
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                    }
                }
            }

            // ------------------------------------------------------------ AppImages (manuell)
            Card {
                visible: root.appImageItems.length > 0
                Layout.fillWidth: true

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        AppIcon {
                            iconName: "application-x-executable"
                            label: "AppImage"
                            iconSize: 34
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: "AppImages"
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                            }
                            Text {
                                text: "Programme als einzelne Datei. Mit .zsync-Datei aktualisiert Kernwacht sie direkt (nur geänderte Teile werden geladen); ohne .zsync bitte in der App nach Updates suchen."
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }
                    }
                    Repeater {
                        model: root.appImageItems
                        delegate: RowLayout {
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true
                            spacing: 10
                            AppleCheckBox {
                                visible: !modelData.manual
                                checked: !!root.selAppImage[root.appImageKey(modelData, index)]
                                onToggled: root.toggleAppImage(root.appImageKey(modelData, index))
                            }
                            AppIcon {
                                iconName: modelData.icon || "application-x-executable"
                                label: modelData.name || modelData.path
                                iconSize: 32
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 1
                                Text {
                                    text: modelData.name
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 13
                                    font.weight: Font.Medium
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Text {
                                    text: modelData.path || ""
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                    elide: Text.ElideMiddle
                                    Layout.fillWidth: true
                                }
                            }
                            Rectangle {
                                implicitWidth: manualTxt.implicitWidth + 14
                                implicitHeight: 19
                                radius: 9
                                color: modelData.manual ? Qt.alpha(Theme.warn, 0.15) : Qt.alpha(Theme.accent, 0.14)
                                Text {
                                    id: manualTxt
                                    anchors.centerIn: parent
                                    text: "Manuell"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: Theme.warn
                                }
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Ruhzustand
            Item {
                visible: !!(result && result.total === 0 && !checking && errorText.length === 0)
                Layout.fillWidth: true
                implicitHeight: 170
                ColumnLayout {
                    anchors.centerIn: parent
                    spacing: 10
                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        width: 58; height: 58; radius: 29
                        color: Qt.alpha(Theme.ok, 0.14)
                        border.color: Qt.alpha(Theme.ok, 0.35)
                        border.width: 1
                        Text {
                            anchors.centerIn: parent
                            text: "✓"
                            font.pixelSize: 27
                            font.weight: Font.Bold
                            color: Theme.ok
                        }
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "Alles auf dem neuesten Stand."
                        font.family: Theme.fontFamily
                        font.pixelSize: 15
                        font.weight: Font.Medium
                        color: Theme.textPrimary
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: result && result.ts ? root.fmtWhen(result.ts) : ""
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }
            }

            // ------------------------------------------------------------ Log (standardmäßig geschlossen)
            Card {
                visible: root.busy || root.logText.length > 0
                Layout.fillWidth: true

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Controls.BusyIndicator {
                        visible: root.busy
                        width: 18; height: 18
                        running: root.busy
                    }
                    Text {
                        text: root.busy ? (statusText.length > 0 ? statusText : "Installiere …") : "Fertig – technische Details"
                        font.family: Theme.fontFamily
                        font.pixelSize: 13
                        color: Theme.textPrimary
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                    }
                    PillButton {
                        text: root.logVisible ? "Details ausblenden" : "Details anzeigen"
                        onClicked: root.logVisible = !root.logVisible
                    }
                }

                Item {
                    Layout.fillWidth: true
                    implicitHeight: root.logVisible ? 170 : 0
                    clip: true
                    Behavior on implicitHeight { NumberAnimation { duration: Theme.animMs; easing.type: Theme.easingSpring } }
                    Controls.ScrollView {
                        anchors.fill: parent
                        clip: true
                        Controls.TextArea {
                            text: root.logText
                            readOnly: true
                            wrapMode: TextEdit.Wrap
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            selectByMouse: true
                            background: null
                            color: Theme.textSecondary
                        }
                    }
                }
            }

            Item { Layout.preferredHeight: 10 }
        }
    }

    // ------------------------------------------------------------ Dialoge
    GlassDialog {
        id: restartConfirm
        title: "Jetzt neu starten?"
        ColumnLayout {
            anchors.fill: parent
            spacing: 10
            Text {
                text: "Der Computer startet jetzt neu. Alle offenen Programme werden geschlossen – speichere deine Arbeit zuerst."
                font.family: Theme.fontFamily
                font.pixelSize: 13
                color: Theme.textPrimary
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }
        footer: RowLayout {
            spacing: 8
            Item { Layout.fillWidth: true }
            PillButton { text: "Später"; onClicked: restartConfirm.reject() }
            PrimaryButton {
                text: "Jetzt neu starten"
                onClicked: {
                    restartConfirm.accept()
                    backend.helper.start("reboot", [])
                }
            }
        }
    }

    GlassDialog {
        id: historyDialog
        title: "Update-Verlauf"
        width: Math.min(560, winWidth())
        function winWidth() { return parent ? parent.width : 800 }

        ColumnLayout {
            anchors.fill: parent
            spacing: 8
            Controls.ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: 380
                clip: true
                ColumnLayout {
                    width: parent.width
                    spacing: 6
                    Repeater {
                        model: root.historyEntries
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 10
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                Text {
                                    text: modelData.title + (modelData.count ? " (" + modelData.count + ")" : "")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 13
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Text {
                                    visible: !!(modelData.detail && modelData.detail.length > 0)
                                    text: modelData.detail
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }
                            Text {
                                text: modelData.date || ""
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textSecondary
                            }
                        }
                    }
                    Text {
                        visible: root.historyEntries.length === 0
                        text: "Der Verlauf wird geladen … oder es wurde noch nichts installiert."
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }
            }
        }
        footer: RowLayout {
            spacing: 8
            Item { Layout.fillWidth: true }
            PillButton { text: "Schließen"; onClicked: historyDialog.reject() }
        }
    }
}
