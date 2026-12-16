import QtQuick
import Kernwacht

// App-Icon mit stilvollem Monogramm-Fallback: Zeigt das echte Icon, sobald
// es geladen ist – sonst ein abgerundetes Buchstaben-Badge im Glas-Stil.
// So gibt es niemals kaputte Platzhalter oder leere Rahmen.
Item {
    id: root
    property string iconName: ""
    property string label: ""
    property real iconSize: 40
    // Hängt an der Backend-Revision, damit Icons nach Theme-/Index-Wechsel neu laden
    readonly property int _iconRevision: backend && backend.iconRevision !== undefined
        ? backend.iconRevision : 0

    implicitWidth: iconSize
    implicitHeight: iconSize

    readonly property string _initials: {
        var t = (root.label || root.iconName || "?").trim()
        if (!t.length) return "?"
        var parts = t.split(/\s+/)
        var out = parts[0].charAt(0).toUpperCase()
        if (parts.length > 1 && out.length < 2)
            out += parts[1].charAt(0).toUpperCase()
        else if (t.indexOf(".") > 0) {
            var segs = t.split(".")
            var last = segs[segs.length - 1]
            if (last.length > 1) out = last.charAt(0).toUpperCase()
        }
        return out
    }

    readonly property int _hash: {
        var s = root.label || root.iconName || ""
        var h = 0
        for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0
        return h
    }
    readonly property color _badgeColor: {
        var palette = [Theme.accent, Theme.teal, Theme.indigo, Theme.ok, Theme.warn]
        var c = palette[root._hash % palette.length]
        return c !== undefined ? c : Theme.accent
    }

    Rectangle {
        anchors.fill: parent
        radius: Math.max(8, root.iconSize * 0.28)
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.lighter(root._badgeColor, 1.18) }
            GradientStop { position: 1.0; color: root._badgeColor }
        }
        border.color: Theme.glassBorder
        border.width: 1
        visible: img.status !== Image.Ready

        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: 6
            anchors.rightMargin: 6
            anchors.topMargin: 1
            height: 1
            color: Theme.glassRim
        }
        Text {
            anchors.centerIn: parent
            text: root._initials
            font.family: Theme.fontFamily
            font.pixelSize: Math.max(12, root.iconSize * 0.38)
            font.weight: Font.DemiBold
            color: "#FFFFFF"
        }
    }

    Image {
        id: img
        anchors.fill: parent
        fillMode: Image.PreserveAspectFit
        sourceSize: Qt.size(96, 96)
        asynchronous: true
        cache: false
        // iconsReady/iconRevision halten das Bild aktuell, sobald der Index bereit ist
        source: backend && backend.iconsReady && root._iconRevision >= 0 && root.iconName.length > 0
            ? backend.iconUrlThemed(root.iconName, Theme.dark) : ""
    }
}
