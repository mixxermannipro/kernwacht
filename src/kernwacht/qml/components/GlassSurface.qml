import QtQuick
import QtQuick.Effects
import QtQuick.Layouts
import Kernwacht

// Echte Liquid-Glass-Fläche (Qt 6): Hintergrund-Unschärfe über
// ShaderEffectSource + MultiEffect (blurMax konstant 32, niemals animiert).
// Ohne backgroundItem (z. B. in langen Listen) bleibt es beim performanten
// transluzenten Fill mit Specular-Rim – dort ist Live-Blur zu teuer.
Item {
    id: root
    property Item backgroundItem: null
    property int radius: Theme.radiusLarge
    property int contentMargins: 16
    property bool elevated: false

    implicitWidth: contentCol.implicitWidth + contentMargins * 2
    implicitHeight: contentCol.implicitHeight + contentMargins * 2

    // Wichtig für sauberes Schließen: Quelle abkoppeln, bevor Qt Objekte löscht.
    Component.onDestruction: capture.sourceItem = null

    // Maske für die abgerundeten Ecken des Blur-Ergebnisses
    Rectangle {
        id: maskRect
        anchors.fill: parent
        radius: root.radius
        color: "white"
        visible: false
    }

    ShaderEffectSource {
        id: capture
        anchors.fill: parent
        visible: false
        live: root.backgroundItem !== null
        sourceItem: root.backgroundItem
        sourceRect: {
            if (!root.backgroundItem) return Qt.rect(0, 0, 0, 0)
            var p = root.mapToItem(root.backgroundItem, 0, 0)
            return Qt.rect(p.x, p.y, root.width, root.height)
        }
    }

    MultiEffect {
        anchors.fill: parent
        visible: root.backgroundItem !== null
        source: capture
        autoPaddingEnabled: false
        blurEnabled: !Theme.reduceTransparency
        blurMax: 32
        maskEnabled: true
        maskSource: maskRect
    }

    // Tönung + Border + Lichtkante oben (Specular Rim)
    Rectangle {
        id: tint
        anchors.fill: parent
        radius: root.radius
        gradient: Gradient {
            GradientStop { position: 0.0; color: root.elevated ? Theme.glassSheetTop : Theme.glassFillTop }
            GradientStop { position: 1.0; color: root.elevated ? Theme.glassSheetBottom : Theme.glassFillBottom }
        }
        border.color: Theme.glassBorder
        border.width: 1
    }

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.leftMargin: root.radius
        anchors.rightMargin: root.radius
        anchors.topMargin: 1
        height: 1
        color: Theme.glassSpecular
    }

    default property alias content: contentCol.data

    ColumnLayout {
        id: contentCol
        anchors.fill: parent
        anchors.margins: root.contentMargins
        spacing: 8
    }
}
