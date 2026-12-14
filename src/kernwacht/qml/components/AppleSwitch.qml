import QtQuick
import Kernwacht

// Apple-Style Pill-Switch mit gleitendem Knopf.
Item {
    id: root
    property bool checked: false
    signal toggled(bool checked)

    implicitWidth: 40
    implicitHeight: 22

    Rectangle {
        id: track
        anchors.fill: parent
        radius: height / 2
        color: root.checked ? Theme.ok : (ma.containsMouse ? Theme.surfaceHover : Theme.surfaceGrouped)
        border.color: root.checked ? Theme.ok : Theme.hairlineEffective
        border.width: 1

        Behavior on color { ColorAnimation { duration: 170; easing.type: Easing.OutCubic } }
        Behavior on border.color { ColorAnimation { duration: 170; easing.type: Easing.OutCubic } }

        Rectangle {
            id: thumb
            width: 18
            height: 18
            radius: 9
            y: 2
            x: root.checked ? (track.width - width - 2) : 2
            color: "#FFFFFF"
            scale: ma.pressed ? 0.92 : 1.0

            Behavior on x { SpringAnimation { spring: Theme.springLens; damping: Theme.springLensDamping; epsilon: Theme.springEpsilon } }
            Behavior on scale { SpringAnimation { spring: Theme.springPress; damping: Theme.springPressDamping; epsilon: Theme.springEpsilon } }
        }
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            var next = !root.checked
            root.checked = next
            root.toggled(next)
        }
    }
}
