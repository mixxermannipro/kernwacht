import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Kernwacht

// Haupt-Aktionsbutton (Pill, Akzentfarbe).
Item {
    id: root
    property string text: ""
    property bool busy: false
    signal clicked()

    implicitWidth: label.implicitWidth + 36 + (root.busy ? 22 : 0)
    implicitHeight: 34
    scale: ma.pressed && root.enabled && !root.busy ? 0.96 : 1.0
    Behavior on scale { SpringAnimation { spring: Theme.springPress; damping: Theme.springPressDamping; epsilon: Theme.springEpsilon } }
    Behavior on implicitWidth { NumberAnimation { duration: Theme.animMs; easing.type: Easing.OutCubic } }

    Rectangle {
        id: bgRect
        anchors.fill: parent
        radius: height / 2
        color: !root.enabled ? Qt.alpha(Theme.accent, 0.4)
             : ma.pressed ? Qt.darker(Theme.accent, 1.12)
             : ma.containsMouse ? Theme.accentHover : Theme.accent
        Behavior on color { ColorAnimation { duration: Theme.animMs; easing.type: Easing.OutCubic } }
    }

    RowLayout {
        anchors.centerIn: parent
        spacing: 8
        BusyIndicator {
            visible: root.busy
            width: 14; height: 14
            running: root.busy
        }
        Text {
            id: label
            text: root.busy ? "Bitte warten …" : root.text
            font.family: Theme.fontFamily
            font.pixelSize: 13
            font.weight: Font.Medium
            color: Theme.accentText
        }
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        enabled: root.enabled && !root.busy
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }
}