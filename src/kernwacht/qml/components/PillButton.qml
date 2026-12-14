import QtQuick
import QtQuick.Layouts
import Kernwacht

// Dezente Pill (Filter, Toggle, Segment) – selected-Zustand mit Akzent.
Item {
    id: root
    property string text: ""
    property bool selected: false
    property color dotColor: "transparent"
    readonly property bool hasDot: dotColor.a > 0.01
    signal clicked()

    implicitWidth: contentRow.implicitWidth + 28
    implicitHeight: 30
    scale: ma.pressed && root.enabled ? 0.96 : 1.0
    Behavior on scale { SpringAnimation { spring: Theme.springPress; damping: Theme.springPressDamping; epsilon: Theme.springEpsilon } }

    Rectangle {
        id: bgRect
        anchors.fill: parent
        radius: height / 2
        color: root.selected ? Theme.accent
             : ma.containsMouse && root.enabled ? Theme.surfaceHover : Theme.surfaceGrouped
        border.color: root.selected ? Theme.accent : Theme.hairlineEffective
        border.width: 1
        Behavior on color { ColorAnimation { duration: Theme.animMs; easing.type: Easing.OutCubic } }
        Behavior on border.color { ColorAnimation { duration: Theme.animMs; easing.type: Easing.OutCubic } }
    }

    RowLayout {
        id: contentRow
        anchors.centerIn: parent
        spacing: 6

        Rectangle {
            visible: root.hasDot
            width: 7
            height: 7
            radius: 3.5
            color: root.selected ? Theme.accentText : root.dotColor
            Layout.alignment: Qt.AlignVCenter
        }

        Text {
            id: label
            text: root.text
            font.family: Theme.fontFamily
            font.pixelSize: 13
            color: root.selected ? Theme.accentText
                 : root.enabled ? Theme.text : Theme.subtext
        }
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        enabled: root.enabled
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }
}