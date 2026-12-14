import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import "../components"
import Kernwacht

// Task-Manager: 3 Glass-Kennzahlen, „Geöffnete Apps“ (gebündelt, Standard)
// und „Hintergrund“. Polling läuft nur, solange diese Ansicht sichtbar ist.
ColumnLayout {
    id: root
    spacing: 12

    signal toastRequested(string msg, bool isError)

    readonly property bool needsTicks: true

    property var snap: ({})
    property string tab: "apps"          // apps | background
    property var expanded: ({})
    property var killTarget: null        // {name, pids:[...]}
    property bool killForce: false
    property string bgSearch: ""
    property string bgSort: "cpu"        // cpu | mem

    readonly property var appGroups: root.toArr(root.snap.app_groups)
    readonly property var procs: root.toArr(root.snap.procs)
    readonly property bool hasData: root.snap && root.snap.ts !== undefined
    readonly property var cpu: snap.cpu || ({})
    readonly property var mem: snap.mem || ({})
    readonly property var disks: root.toArr(snap.disks)
    readonly property var rootDisk: {
        for (var i = 0; i < root.disks.length; i++)
            if (root.disks[i].mount === "/") return root.disks[i]
        return root.disks.length > 0 ? root.disks[0] : ({})
    }
    readonly property var insights: root.toArr(backend.insightsList)
    readonly property var firstInsight: root.insights.length > 0 ? root.insights[0] : null

    readonly property var userGroups: {
        var out = []
        for (var i = 0; i < root.appGroups.length; i++)
            if (root.appGroups[i].kind === "app") out.push(root.appGroups[i])
        return out
    }
    readonly property var backgroundGroups: {
        var out = []
        for (var i = 0; i < root.appGroups.length; i++)
            if (root.appGroups[i].kind === "system") out.push(root.appGroups[i])
        var q = root.bgSearch.toLowerCase()
        if (q.length > 0)
            out = out.filter(function (g) {
                return (g.name || "").toLowerCase().indexOf(q) >= 0
                    || root.procsOf(g.id).some(function (p) { return (p.name || "").toLowerCase().indexOf(q) >= 0 })
            })
        out.sort(function (a, b) {
            return root.bgSort === "mem" ? (b.rss - a.rss) : (b.cpu - a.cpu)
        })
        return out
    }

    Connections {
        target: backend.monitor
        function onTick(s) { root.snap = s }
    }

    function toArr(x) {
        if (!x) return []
        if (Array.isArray(x)) return x
        var out = []
        for (var i = 0; i < x.length; i++) out.push(x[i])
        return out
    }

    function procsOf(groupId) {
        var out = []
        for (var i = 0; i < root.procs.length; i++)
            if (root.procs[i].group === groupId) out.push(root.procs[i])
        return out
    }

    function isExpanded(groupId) { return root.expanded[groupId] === true }

    function toggleExpanded(groupId) {
        var e = Object.assign({}, root.expanded)
        e[groupId] = !e[groupId]
        root.expanded = e
    }

    function fmtGb(bytes) {
        if (bytes === null || bytes === undefined || !bytes) return "0 GB"
        if (bytes >= 1024 * 1024 * 1024) return (bytes / 1024 / 1024 / 1024).toFixed(1).replace(".", ",") + " GB"
        if (bytes >= 1024 * 1024) return (bytes / 1024 / 1024).toFixed(0) + " MB"
        return (bytes / 1024).toFixed(0) + " KB"
    }

    function fmtCpu(v) { return (v || 0).toFixed(1).replace(".", ",") + " %" }

    function cpuWord(v) {
        if (v < 15) return "Ruhig"
        if (v < 60) return "Aktiv"
        return "Stark ausgelastet"
    }

    function groupPids(g) {
        var out = []
        var ps = root.procsOf(g.id)
        for (var i = 0; i < ps.length; i++)
            if (ps[i].is_user && !ps[i].protected) out.push(ps[i].pid)
        if (out.length === 0 && g.pids) {
            var gp = root.toArr(g.pids)
            for (var j = 0; j < gp.length; j++) out.push(gp[j])
        }
        return out
    }

    function killGroup(g, force) {
        var pids = root.groupPids(g)
        if (pids.length === 0) {
            root.toastRequested("„" + g.name + "“ kann nicht beendet werden.", true)
            return
        }
        root.killTarget = { name: g.name, pids: pids }
        root.killForce = force
        killDialog.open()
    }

    function killOne(p, force) {
        root.killTarget = { name: p.name, pids: [p.pid] }
        root.killForce = force
        killDialog.open()
    }

    // ------------------------------------------------------------ Kopf
    RowLayout {
        Layout.fillWidth: true
        spacing: 10

        ColumnLayout {
            spacing: 1
            Text {
                text: "Task-Manager"
                font.family: Theme.fontFamily
                font.pixelSize: 20
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            Text {
                text: root.hasData
                    ? root.userGroups.length + " Apps geöffnet · " + root.procs.length + " Prozesse laufen"
                    : "Wird geladen …"
                font.family: Theme.fontFamily
                font.pixelSize: 12
                color: Theme.textSecondary
            }
        }
        Item { Layout.fillWidth: true }
        SegmentedControl {
            model: ["Geöffnete Apps", "Hintergrund"]
            currentIndex: root.tab === "background" ? 1 : 0
            onSelected: (i) => root.tab = i === 1 ? "background" : "apps"
        }
    }

    // ------------------------------------------------------------ Hinweis-Banner
    Card {
        visible: root.firstInsight !== null && root.tab === "apps"
        Layout.fillWidth: true
        contentMargins: 14
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Rectangle {
                width: 10; height: 10; radius: 5
                color: Theme.warn
                Layout.alignment: Qt.AlignVCenter
            }
            Text {
                Layout.fillWidth: true
                text: root.firstInsight ? root.firstInsight.text : ""
                font.family: Theme.fontFamily
                font.pixelSize: 13
                color: Theme.textPrimary
                wrapMode: Text.WordWrap
            }
            PillButton {
                visible: !!(root.firstInsight && root.firstInsight.actions && root.firstInsight.actions.length > 0)
                text: root.firstInsight && root.firstInsight.actions && root.firstInsight.actions.length > 0
                    ? root.firstInsight.actions[0].label : ""
                onClicked: {
                    var acts = root.firstInsight.actions
                    if (acts && acts.length > 0 && acts[0].id === "terminate") {
                        var pids = root.toArr(acts[0].payload)
                        var done = 0
                        for (var i = 0; i < pids.length; i++)
                            if (backend.killProc(pids[i], false)) done++
                        root.toastRequested(done > 0 ? "App beendet" : "App konnte nicht beendet werden", done === 0)
                    }
                }
            }
        }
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

            // ------------------------------------------------------------ 3 Kennzahlen
            GridLayout {
                Layout.fillWidth: true
                columns: root.width >= 760 ? 3 : 1
                columnSpacing: 12
                rowSpacing: 12

                Card {
                    glass: true
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentMargins: 16
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        RowLayout {
                            Layout.fillWidth: true
                            ColumnLayout {
                                spacing: 0
                                Text {
                                    text: "PROZESSOR"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: Theme.textSecondary
                                }
                                Text {
                                    text: "Prozessor (CPU)"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: Theme.textPrimary
                                }
                            }
                            Item { Layout.fillWidth: true }
                            Text {
                                text: (root.cpu.percent || 0).toFixed(0).replace(".", ",") + " %"
                                font.family: Theme.fontFamily
                                font.pixelSize: 22
                                font.weight: Font.DemiBold
                                color: (root.cpu.percent || 0) > 85 ? Theme.warn : Theme.textPrimary
                            }
                        }
                        Sparkline {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 44
                            values: root.toArr(root.cpu.history)
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                text: root.cpuWord(root.cpu.percent || 0)
                                    + (root.cpu.cores ? " · " + root.cpu.cores + " Kerne" : "")
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                visible: root.cpu.temp !== null && root.cpu.temp !== undefined
                                text: root.cpu.temp !== null && root.cpu.temp !== undefined
                                    ? root.cpu.temp.toFixed(0) + " °C" : ""
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: root.cpu.temp > 85 ? Theme.warn : Theme.textSecondary
                            }
                        }
                    }
                }

                Card {
                    glass: true
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentMargins: 16
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        RowLayout {
                            Layout.fillWidth: true
                            ColumnLayout {
                                spacing: 0
                                Text {
                                    text: "ARBEITSSPEICHER"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: Theme.textSecondary
                                }
                                Text {
                                    text: "Arbeitsspeicher (RAM)"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: Theme.textPrimary
                                }
                            }
                            Item { Layout.fillWidth: true }
                            Text {
                                text: (root.mem.percent || 0).toFixed(0) + " %"
                                font.family: Theme.fontFamily
                                font.pixelSize: 22
                                font.weight: Font.DemiBold
                                color: (root.mem.percent || 0) > 85 ? Theme.warn : Theme.textPrimary
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: 10
                            radius: 5
                            color: Theme.surfaceGrouped
                            clip: true
                            Rectangle {
                                height: parent.height
                                width: parent.width * (root.mem.total_kb ? Math.min(1, (root.mem.used_kb || 0) / root.mem.total_kb) : 0)
                                radius: 5
                                color: (root.mem.percent || 0) > 85 ? Theme.warn : Theme.accent
                                Behavior on width { NumberAnimation { duration: 300; easing.type: Theme.easingSpring } }
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: root.fmtGb((root.mem.used_kb || 0) * 1024) + " von "
                                + root.fmtGb((root.mem.total_kb || 0) * 1024) + " genutzt"
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            elide: Text.ElideRight
                        }
                        Text {
                            Layout.fillWidth: true
                            text: root.mem.swap_total_kb > 0
                                ? "Frei: " + root.fmtGb((root.mem.available_kb || 0) * 1024)
                                : "Frei: " + root.fmtGb((root.mem.available_kb || 0) * 1024)
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                            color: Theme.textSecondary
                            elide: Text.ElideRight
                        }
                    }
                }

                Card {
                    glass: true
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentMargins: 16
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        RowLayout {
                            Layout.fillWidth: true
                            ColumnLayout {
                                spacing: 0
                                Text {
                                    text: "SPEICHERPLATZ"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: Theme.textSecondary
                                }
                                Text {
                                    text: "Speicher"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: Theme.textPrimary
                                }
                            }
                            Item { Layout.fillWidth: true }
                            Text {
                                text: root.rootDisk.percent !== undefined ? root.rootDisk.percent.toFixed(0) + " %" : "–"
                                font.family: Theme.fontFamily
                                font.pixelSize: 22
                                font.weight: Font.DemiBold
                                color: (root.rootDisk.percent || 0) > 90 ? Theme.warn : Theme.textPrimary
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: 10
                            radius: 5
                            color: Theme.surfaceGrouped
                            clip: true
                            Rectangle {
                                height: parent.height
                                width: parent.width * Math.min(1, (root.rootDisk.percent || 0) / 100)
                                radius: 5
                                color: (root.rootDisk.percent || 0) > 90 ? Theme.warn : Theme.teal
                                Behavior on width { NumberAnimation { duration: 300; easing.type: Theme.easingSpring } }
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: root.rootDisk.total
                                ? root.fmtGb(root.rootDisk.used || 0) + " von " + root.fmtGb(root.rootDisk.total) + " belegt"
                                : "Speicherplatz wird ermittelt …"
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            color: Theme.textSecondary
                            elide: Text.ElideRight
                        }
                        Text {
                            Layout.fillWidth: true
                            text: root.rootDisk.free ? "Noch frei: " + root.fmtGb(root.rootDisk.free) : ""
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                            color: Theme.textSecondary
                            elide: Text.ElideRight
                        }
                    }
                }
            }

            // ------------------------------------------------------------ Geöffnete Apps
            Card {
                visible: root.tab === "apps"
                Layout.fillWidth: true
                contentSpacing: 4

                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        text: "Geöffnete Apps"
                        font.family: Theme.fontFamily
                        font.pixelSize: 15
                        font.weight: Font.Medium
                        color: Theme.textPrimary
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: root.userGroups.length + " Apps"
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }

                Text {
                    visible: root.userGroups.length === 0
                    text: root.hasData ? "Derzeit laufen keine eigenen Programme." : "Liste wird gerade erstellt …"
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    color: Theme.textSecondary
                }

                Repeater {
                    model: root.tab === "apps" ? root.userGroups : []
                    delegate: groupRowComponent
                }
            }

            // ------------------------------------------------------------ Hintergrund
            ColumnLayout {
                visible: root.tab === "background"
                Layout.fillWidth: true
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    AppleSearchField {
                        Layout.fillWidth: true
                        Layout.maximumWidth: 320
                        placeholderText: "Hintergrund-Dienste durchsuchen …"
                        onTextEdited: (t) => root.bgSearch = t
                    }
                    Item { Layout.fillWidth: true }
                    PillButton {
                        text: "Nach Prozessor"
                        selected: root.bgSort === "cpu"
                        onClicked: root.bgSort = "cpu"
                    }
                    PillButton {
                        text: "Nach Speicher"
                        selected: root.bgSort === "mem"
                        onClicked: root.bgSort = "mem"
                    }
                }

                Card {
                    Layout.fillWidth: true
                    contentSpacing: 4
                    Text {
                        text: "Hintergrund & System"
                        font.family: Theme.fontFamily
                        font.pixelSize: 15
                        font.weight: Font.Medium
                        color: Theme.textPrimary
                    }
                    Text {
                        text: "Diese Dienste gehören zum Betriebssystem und laufen im Hintergrund. Sie brauchen in der Regel keine Aufmerksamkeit."
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Text {
                        visible: root.backgroundGroups.length === 0
                        text: "Keine Hintergrund-Dienste gefunden."
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                    Repeater {
                        model: root.tab === "background" ? root.backgroundGroups : []
                        delegate: groupRowComponent
                    }
                }
            }

            Item { Layout.preferredHeight: 8 }
        }
    }

    // ------------------------------------------------------------ Gruppen-Zeile
    Component {
        id: groupRowComponent
        ColumnLayout {
            id: groupRowRoot
            required property var modelData
            readonly property bool open: root.isExpanded(modelData.id)
            Layout.fillWidth: true
            spacing: 0

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 58
                radius: Theme.radiusSmall
                color: rowMa.containsMouse ? Theme.surfaceHover : "transparent"
                Behavior on color { ColorAnimation { duration: Theme.animFastMs; easing.type: Theme.easingSpring } }

                RowLayout {
                    z: 2
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    spacing: 10

                    AppIcon {
                        iconName: modelData.icon || "application-x-executable"
                        label: modelData.name
                        iconSize: 36
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        RowLayout {
                            spacing: 6
                            Text {
                                Layout.fillWidth: true
                                text: modelData.name
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                font.weight: Font.Medium
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                            }
                            Rectangle {
                                visible: modelData.kind === "system" || modelData.protected
                                implicitWidth: badgeText.implicitWidth + 14
                                implicitHeight: 18
                                radius: 9
                                color: Qt.alpha(modelData.kind === "system" ? Theme.textSecondary : Theme.warn, 0.16)
                                Text {
                                    id: badgeText
                                    anchors.centerIn: parent
                                    text: modelData.kind === "system" ? "System" : "Geschützt"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: modelData.kind === "system" ? Theme.textSecondary : Theme.warn
                                }
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: modelData.count + (modelData.count === 1 ? " Prozess" : " Prozesse")
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                            color: Theme.textSecondary
                            elide: Text.ElideRight
                        }
                    }

                    Text {
                        text: root.fmtCpu(modelData.cpu)
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textPrimary
                        horizontalAlignment: Text.AlignRight
                        Layout.preferredWidth: 58
                        Layout.alignment: Qt.AlignVCenter
                    }
                    Text {
                        text: root.fmtGb(modelData.rss)
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        color: Theme.textPrimary
                        horizontalAlignment: Text.AlignRight
                        Layout.preferredWidth: 70
                        Layout.alignment: Qt.AlignVCenter
                    }

                    PillButton {
                        visible: modelData.kind === "app" && !modelData.protected
                        text: "Beenden"
                        onClicked: root.killGroup(modelData, false)
                    }
                    DotMenu {
                        visible: modelData.kind === "app" && !modelData.protected
                        Layout.alignment: Qt.AlignVCenter
                        Controls.MenuItem {
                            text: "Beenden"
                            onTriggered: root.killGroup(modelData, false)
                        }
                        Controls.MenuItem {
                            text: "Sofort beenden"
                            onTriggered: root.killGroup(modelData, true)
                        }
                    }

                    Text {
                        text: "›"
                        font.family: Theme.fontFamily
                        font.pixelSize: 18
                        color: Theme.textSecondary
                        Layout.alignment: Qt.AlignVCenter
                        Layout.preferredWidth: 16
                        horizontalAlignment: Text.AlignHCenter
                        rotation: groupRowRoot.open ? 90 : 0
                        Behavior on rotation { NumberAnimation { duration: Theme.animMs; easing.type: Theme.easingSpring } }
                    }
                }

                MouseArea {
                    id: rowMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.toggleExpanded(modelData.id)
                }
            }

            Item {
                Layout.fillWidth: true
                implicitHeight: groupRowRoot.open ? detailCol.implicitHeight : 0
                clip: true
                Behavior on implicitHeight { NumberAnimation { duration: Theme.animMs; easing.type: Theme.easingSpring } }

                ColumnLayout {
                    id: detailCol
                    width: parent.width
                    spacing: 0

                    Repeater {
                        model: groupRowRoot.open ? root.procsOf(groupRowRoot.modelData.id) : []
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.leftMargin: 52
                            Layout.rightMargin: 10
                            implicitHeight: 34
                            spacing: 8

                            Text {
                                text: modelData.name
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: root.fmtCpu(modelData.cpu)
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                horizontalAlignment: Text.AlignRight
                                Layout.preferredWidth: 54
                            }
                            Text {
                                text: root.fmtGb(modelData.rss)
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textSecondary
                                horizontalAlignment: Text.AlignRight
                                Layout.preferredWidth: 60
                            }
                            PillButton {
                                text: "Beenden"
                                visible: modelData.is_user
                                onClicked: root.killOne(modelData, false)
                            }
                            DotMenu {
                                visible: modelData.is_user
                                Controls.MenuItem {
                                    text: "Sofort beenden"
                                    onTriggered: root.killOne(modelData, true)
                                }
                            }
                        }
                    }

                    Text {
                        visible: groupRowRoot.open && root.procsOf(groupRowRoot.modelData.id).length === 0
                        text: "Keine laufenden Prozesse mehr in dieser App."
                        font.family: Theme.fontFamily
                        font.pixelSize: 11
                        color: Theme.textSecondary
                        Layout.leftMargin: 52
                        Layout.bottomMargin: 8
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------ Bestätigung
    GlassDialog {
        id: killDialog
        title: root.killForce ? "Sofort beenden?" : "App beenden?"
        ColumnLayout {
            anchors.fill: parent
            spacing: 8
            Text {
                text: root.killTarget ? "„" + root.killTarget.name + "“ beenden?" : ""
                font.family: Theme.fontFamily
                font.pixelSize: 15
                font.weight: Font.Medium
                color: Theme.textPrimary
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Text {
                text: root.killForce
                    ? "Die App wird sofort beendet. Ungespeicherte Daten gehen verloren."
                    : "Die App bekommt eine Chance, offene Arbeit zu speichern, und wird dann beendet."
                font.family: Theme.fontFamily
                font.pixelSize: 12
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }
        footer: RowLayout {
            spacing: 8
            Item { Layout.fillWidth: true }
            PillButton { text: "Abbrechen"; onClicked: killDialog.reject() }
            PrimaryButton {
                text: root.killForce ? "Sofort beenden" : "Beenden"
                onClicked: {
                    if (root.killTarget) {
                        var pids = root.toArr(root.killTarget.pids)
                        var done = 0
                        for (var i = 0; i < pids.length; i++)
                            if (backend.killProc(pids[i], root.killForce)) done++
                        root.toastRequested(
                            done > 0 ? root.killTarget.name + " beendet."
                                     : root.killTarget.name + " konnte nicht beendet werden.",
                            done === 0)
                    }
                    killDialog.accept()
                }
            }
        }
    }
}
