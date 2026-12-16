import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import "../components"
import Kernwacht

// Einstellungen: Passwort & Sicherheit, Automatische Updates, Darstellung,
// Systempflege & Systemstart (Autostart, Aufräumen, Energieprofil).
ColumnLayout {
    id: root
    spacing: 12

    signal toastRequested(string msg, bool isError)

    property string themeMode: backend.settings.value("theme") || "dark"
    property string bgInterval: backend.settings.value("background_interval") || "daily"
    property bool autoCheck: backend.settings.value("auto_check") !== false
    property bool notifications: backend.settings.value("notifications") !== false
    property bool reduceTransparency: backend.settings.value("reduce_transparency") === true
    property bool reduceMotion: backend.settings.value("reduce_motion") === true
    property bool passwordless: backend.passwordlessEnabled
    property bool timerActive: backend.settings.timer_active()
    property var cleanItems: []
    property var cleanSel: ({})
    property var autostartEntries: []
    property var powerList: []
    property string powerCurrent: ""

    function toArr(x) {
        if (!x) return []
        if (Array.isArray(x)) return x
        var out = []
        for (var i = 0; i < x.length; i++) out.push(x[i])
        return out
    }

    function refreshAll() {
        autostartEntries = root.toArr(backend.autostartList())
        powerCurrent = backend.powerCurrent()
        passwordless = backend.passwordlessEnabled
    }

    function fmtBytes(b) {
        if (b === null || b === undefined || !b) return "–"
        var n = b, units = ["B", "KB", "MB", "GB", "TB"]
        var i = 0
        while (n >= 1024 && i < units.length - 1) { n /= 1024; i++ }
        return (i === 0 ? n.toFixed(0) : n.toFixed(1).replace(".", ",")) + " " + units[i]
    }

    readonly property int cleanTotal: {
        var t = 0
        root.cleanItems.forEach(function (x) { if (root.cleanSel[x.id] && x.size) t += x.size })
        return t
    }

    function cleanNow() {
        var steps = []
        root.cleanItems.forEach(function (x) {
            if (!root.cleanSel[x.id]) return
            if (x.id === "dnf-cache") steps.push(["dnf_clean", null])
            else if (x.id === "autoremove") steps.push(["autoremove", null])
            else if (x.id === "flatpak-unused") steps.push(["flatpak_unused", null])
            else if (x.id === "journal") steps.push(["journal", null])
            else if (x.id === "trash") steps.push(["trash", null])
        })
        if (steps.length) {
            root.toastRequested("Aufräumen läuft …", false)
            backend.installer.start_job(steps, null, "clean")
        } else {
            root.toastRequested("Bitte wähle zuerst aus, was aufgeräumt werden soll.", true)
        }
    }

    function profLabel(p) {
        return { "power-saver": "Energiesparen", "balanced": "Ausbalanciert",
                 "performance": "Leistung" }[p] || p
    }

    Component.onCompleted: {
        refreshAll()
        backend.cleaner.sizes_async()
    }

    Connections {
        target: backend.settings
        function onTimerStateChanged() { root.timerActive = backend.settings.timer_active() }
        function onChanged() {
            root.reduceTransparency = backend.settings.value("reduce_transparency") === true
            root.reduceMotion = backend.settings.value("reduce_motion") === true
            root.autoCheck = backend.settings.value("auto_check") !== false
            root.notifications = backend.settings.value("notifications") !== false
            root.bgInterval = backend.settings.value("background_interval") || "daily"
            root.themeMode = backend.settings.value("theme") || "dark"
        }
    }

    Connections {
        target: backend
        function onPasswordlessStateChanged() { root.passwordless = backend.passwordlessEnabled }
        function onPasswordlessFinished(ok) {
            root.passwordless = backend.passwordlessEnabled
            root.toastRequested(ok
                ? (root.passwordless ? "Updates ohne Passwortabfrage aktiviert"
                                     : "Updates ohne Passwortabfrage deaktiviert")
                : "Die Einstellung konnte nicht geändert werden. Die Passwort-Abfrage wurde abgebrochen.",
                !ok)
        }
    }

    Connections {
        target: backend.cleaner
        function onSizesDone(res) {
            root.cleanItems = root.toArr(res.items)
            var s = {}
            root.cleanItems.forEach(function (x) { s[x.id] = x.selected_default })
            root.cleanSel = s
        }
    }

    Connections {
        target: backend.installer
        function onAllDone(res) {
            if (res && res.kind === "clean") {
                var hasFail = res.failed && res.failed.length > 0
                root.toastRequested(hasFail ? "Aufräumen mit Teilfehlern beendet" : "Aufräumen abgeschlossen", hasFail)
                backend.cleaner.sizes_async()
            }
            if (res && res.kind === "app_install") {
                backend.apps.scan_async()
                backend.refreshIcons()
            }
        }
    }

    Connections {
        target: backend.autostart
        function onChanged() { root.autostartEntries = root.toArr(backend.autostartList()) }
    }

    Connections {
        target: backend.power
        function onProfileChanged(p) { root.powerCurrent = p }
    }

    Controls.ScrollView {
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth
        Controls.ScrollBar.vertical.policy: Controls.ScrollBar.AsNeeded

        ColumnLayout {
            width: parent.width
            spacing: 12

            // ------------------------------------------------------------ Passwort & Sicherheit
            Card {
                glass: true
                Layout.fillWidth: true
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Text {
                        text: "Passwort & Sicherheit"
                        font.family: Theme.fontFamily
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }
                    Text {
                        text: "Normalerweise fragt Kernwacht beim Installieren einmal um dein Passwort und merkt sich die Freigabe für die Dauer dieses Vorgangs. Dein Passwort wird niemals gespeichert."
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                text: "Updates ohne Passwortabfrage installieren"
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                font.weight: Font.Medium
                                color: Theme.textPrimary
                                wrapMode: Text.WordWrap
                            }
                            Text {
                                text: "Installiert System- und App-Updates per Klick ohne erneute Passwortabfrage. Dein Passwort wird niemals gespeichert – die Freigabe erfolgt sicher über das Fedora-Rechtesystem (Polkit)."
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            Text {
                                text: root.passwordless ? "Aktiv ✓ Nur für Updates – alles andere fragt weiter nach dem Passwort."
                                    : "Aus – jede Installation fragt einmal um dein Passwort."
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                font.weight: Font.Medium
                                color: root.passwordless ? Theme.ok : Theme.textSecondary
                            }
                        }
                        AppleSwitch {
                            checked: root.passwordless
                            enabled: !backend.operationBusy
                            onToggled: (on) => {
                                if (!backend.setPasswordlessUpdates(on))
                                    root.toastRequested("Die Einstellung konnte gerade nicht geändert werden – ein anderer Vorgang läuft.", true)
                                root.passwordless = backend.passwordlessEnabled
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Automatische Updates
            Card {
                Layout.fillWidth: true
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Text {
                        text: "Automatische Updates"
                        font.family: Theme.fontFamily
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: "Beim Start automatisch nach Updates suchen"
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                color: Theme.textPrimary
                            }
                            Text {
                                text: "Kernwacht prüft direkt nach dem Öffnen, ob Updates bereitliegen."
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }
                        AppleSwitch {
                            checked: root.autoCheck
                            onToggled: (on) => {
                                root.autoCheck = on
                                backend.settings.set("auto_check", on)
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            text: "Im Hintergrund prüfen:"
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            color: Theme.textPrimary
                        }
                        Item { Layout.fillWidth: true }
                        SegmentedControl {
                            model: ["Täglich", "Wöchentlich", "Manuell"]
                            currentIndex: root.bgInterval === "weekly" ? 1 : (root.bgInterval === "manual" ? 2 : 0)
                            onSelected: (i) => {
                                var keys = ["daily", "weekly", "manual"]
                                root.bgInterval = keys[i]
                                backend.settings.set("background_interval", keys[i])
                                backend.settings.set("interval", keys[i] === "daily" ? "24h" : keys[i])
                            }
                        }
                    }
                    Text {
                        text: "Im Hintergrund läuft nur eine kurze, sofort beendete Prüfung. Installiert wird nie ohne deinen Klick."
                        font.family: Theme.fontFamily
                        font.pixelSize: 11
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: "Benachrichtigungen"
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                color: Theme.textPrimary
                            }
                            Text {
                                text: "Eine kurze Meldung, wenn neue Updates bereitliegen."
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }
                        AppleSwitch {
                            checked: root.notifications
                            onToggled: (on) => {
                                root.notifications = on
                                backend.settings.set("notifications", on)
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Darstellung & Bewegung
            Card {
                Layout.fillWidth: true
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Text {
                        text: "Darstellung & Bewegung"
                        font.family: Theme.fontFamily
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            text: "Design:"
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            color: Theme.textPrimary
                        }
                        Item { Layout.fillWidth: true }
                        SegmentedControl {
                            model: ["Dunkel", "Hell", "Automatisch"]
                            currentIndex: root.themeMode === "light" ? 1 : (root.themeMode === "system" ? 2 : 0)
                            onSelected: (i) => {
                                var keys = ["dark", "light", "system"]
                                root.themeMode = keys[i]
                                backend.settings.set("theme", keys[i])
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: "Reduzierte Bewegung"
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                color: Theme.textPrimary
                            }
                            Text {
                                text: "Ersetzt federnde Animationen durch ruhige, kurze Übergänge."
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }
                        AppleSwitch {
                            checked: root.reduceMotion
                            onToggled: (on) => {
                                root.reduceMotion = on
                                backend.settings.set("reduce_motion", on)
                                Theme.reduceMotion = on
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                text: "Weniger Transparenz"
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                color: Theme.textPrimary
                            }
                            Text {
                                text: "Macht alle Glas-Flächen deckend – ruhigeres Bild, weniger Ablenkung."
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }
                        AppleSwitch {
                            checked: root.reduceTransparency
                            onToggled: (on) => {
                                root.reduceTransparency = on
                                backend.settings.set("reduce_transparency", on)
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Systempflege: Aufräumen
            Card {
                Layout.fillWidth: true
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                text: "Speicher aufräumen"
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                            }
                            Text {
                                text: root.cleanTotal > 0
                                    ? "Sicher freigebbar: " + root.fmtBytes(root.cleanTotal) + " – deine persönlichen Dateien bleiben immer geschützt."
                                    : "Entfernt sicher Zwischenspeicher und ungenutzte Reste. Persönliche Dateien bleiben immer geschützt."
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }
                        PrimaryButton {
                            text: "Jetzt aufräumen"
                            enabled: !backend.operationBusy && root.cleanItems.length > 0
                            busy: backend.installer.busy
                            onClicked: root.cleanNow()
                        }
                    }

                    RowLayout {
                        visible: root.cleanItems.length === 0
                        spacing: 8
                        Controls.BusyIndicator {
                            width: 16; height: 16
                            running: root.cleanItems.length === 0
                        }
                        Text {
                            text: "Speichergrößen werden ermittelt …"
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                        }
                    }

                    Repeater {
                        model: root.cleanItems
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 10
                            AppleCheckBox {
                                checked: !!root.cleanSel[modelData.id]
                                onToggled: (on) => {
                                    var o = Object.assign({}, root.cleanSel)
                                    o[modelData.id] = on
                                    root.cleanSel = o
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.name
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 13
                                    color: Theme.textPrimary
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.desc
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 11
                                    color: Theme.textSecondary
                                    wrapMode: Text.WordWrap
                                }
                            }
                            Text {
                                text: root.fmtBytes(modelData.size)
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                font.weight: Font.Medium
                                color: Theme.textSecondary
                                horizontalAlignment: Text.AlignRight
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Energieprofil (nur wenn verfügbar)
            Card {
                visible: backend.powerAvailable() && root.toArr(backend.powerChoices()).length > 0
                Layout.fillWidth: true
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Text {
                        text: "Energieprofil"
                        font.family: Theme.fontFamily
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }
                    Text {
                        text: "Passt Rechenleistung und Stromverbrauch an – vom ruhigen Sparmodus bis zur vollen Leistung."
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Repeater {
                            model: root.toArr(backend.powerChoices())
                            delegate: Rectangle {
                                required property var modelData
                                readonly property bool isSel: root.powerCurrent === modelData
                                Layout.fillWidth: true
                                implicitHeight: 66
                                radius: Theme.radiusSmall + 2
                                color: isSel ? Qt.alpha(Theme.accent, 0.14)
                                     : profMa.containsMouse ? Theme.surfaceHover : Theme.surfaceGrouped
                                border.color: isSel ? Theme.accent : Theme.hairlineEffective
                                border.width: 1
                                scale: profMa.pressed ? 0.98 : 1.0
                                Behavior on scale {
                                    SpringAnimation {
                                        spring: Theme.springPress
                                        damping: Theme.springPressDamping
                                        epsilon: Theme.springEpsilon
                                    }
                                }
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 12
                                    spacing: 2
                                    Text {
                                        text: root.profLabel(modelData)
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 13
                                        font.weight: isSel ? Font.DemiBold : Font.Medium
                                        color: isSel ? Theme.accent : Theme.textPrimary
                                    }
                                    Text {
                                        text: modelData === "power-saver" ? "Ruhiger, sparsamer Betrieb"
                                            : modelData === "balanced" ? "Optimal für den Alltag"
                                            : "Maximale Leistung"
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 11
                                        color: Theme.textSecondary
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                }
                                MouseArea {
                                    id: profMa
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        if (backend.powerSet(modelData)) {
                                            root.powerCurrent = modelData
                                            root.toastRequested("Energieprofil: " + root.profLabel(modelData), false)
                                        } else {
                                            root.toastRequested("Energieprofil konnte nicht geändert werden", true)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Autostart
            Card {
                Layout.fillWidth: true
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            text: "Apps beim Systemstart"
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                        Item { Layout.fillWidth: true }
                    }
                    Text {
                        text: "Weniger Autostart-Apps = schnellerer Start in den Tag. Du kannst jede App jederzeit wieder einschalten."
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Repeater {
                        model: root.autostartEntries
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 10

                            AppIcon {
                                iconName: modelData.icon || "application-x-executable"
                                label: modelData.name
                                iconSize: 32
                            }
                            Text {
                                Layout.fillWidth: true
                                text: modelData.name
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                            }
                            AppleSwitch {
                                checked: modelData.enabled && !modelData.hidden
                                onToggled: (on) => {
                                    var ok = backend.autostartSet(modelData.source_file, on)
                                    root.toastRequested(
                                        ok ? modelData.name + (on ? " startet jetzt beim Anmelden mit" : " startet nicht mehr automatisch")
                                           : "Autostart-Änderung fehlgeschlagen",
                                        !ok)
                                    if (ok) root.autostartEntries = root.toArr(backend.autostartList())
                                }
                            }
                        }
                    }

                    Text {
                        visible: root.autostartEntries.length === 0
                        text: "Keine Autostart-Apps gefunden."
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }
            }

            // ------------------------------------------------------------ Info
            Card {
                Layout.fillWidth: true
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Text {
                        text: "Info"
                        font.family: Theme.fontFamily
                        font.pixelSize: 15
                        font.weight: Font.Medium
                        color: Theme.textPrimary
                    }
                    Text {
                        text: "Kernwacht · Version " + backend.version()
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                    Text {
                        text: "Hintergrund-Prüfung: " + (root.bgInterval === "manual" ? "manuell" : (root.timerActive ? "aktiv" : "wird beim nächsten Start eingerichtet"))
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                    Text {
                        text: backend.helper.helperAvailable()
                            ? "System-Änderungen: bereit – du wirst nur bei Bedarf um dein Passwort gebeten."
                            : "System-Änderungen: Helfer-Datei nicht gefunden – Updates installieren ist dann nicht möglich."
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: backend.helper.helperAvailable() ? Theme.textSecondary : Theme.warn
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                }
            }

            Item { Layout.preferredHeight: 8 }
        }
    }
}
