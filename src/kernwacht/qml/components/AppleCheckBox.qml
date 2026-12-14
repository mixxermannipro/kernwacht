import QtQuick
import QtQuick.Layouts
import Kernwacht

// Apple-Style abgerundete Checkbox mit weichem Häkchen und Druck-Animation.
Item {
    id: root
    property bool checked: false
    property string text: ""
    signal toggled(bool checked)

    implicitWidth: row.implicitWidth
    implicitHeight: Math.max(22, row.implicitHeight)

    RowLayout {
        id: row
        anchors.verticalCenter: parent.verticalCenter
        spacing: root.text.length > 0 ? 10 : 0

        Rectangle {
            id: box
            width: 20
            height: 20
            radius: 6
            color: root.checked ? Theme.accent
                 : ma.containsMouse ? Theme.surfaceHover : Theme.surfaceGrouped
            border.color: root.checked ? Theme.accent : Theme.hairlineEffective
            border.width: 1
            scale: ma.pressed ? 0.90 : 1.0

            Behavior on color { ColorAnimation { duration: 150; easing.type: Easing.OutCubic } }
            Behavior on border.color { ColorAnimation { duration: 150; easing.type: Easing.OutCubic } }
            Behavior on scale { SpringAnimation { spring: Theme.springPress; damping: Theme.springPressDamping; epsilon: Theme.springEpsilon } }

            Canvas {
                anchors.fill: parent
                opacity: root.checked ? 1.0 : 0.0
                scale: root.checked ? 1.0 : 0.6
                Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                Behavior on scale { SpringAnimation { spring: Theme.springPress; damping: Theme.springPressDamping; epsilon: Theme.springEpsilon } }
                onPaint: {
                    var ctx = getContext("2d")
                    ctx.reset()
                    ctx.strokeStyle = "#FFFFFF"
                    ctx.lineWidth = 2.2
                    ctx.lineCap = "round"
                    ctx.lineJoin = "round"
                    ctx.beginPath()
                    ctx.moveTo(5.5, 10.3)
                    ctx.lineTo(8.6, 13.4)
                    ctx.lineTo(14.6, 6.8)
                    ctx.stroke()
                }
                Component.onCompleted: requestPaint()
            }
        }

        Text {
            visible: root.text.length > 0
            text: root.text
            font.family: Theme.fontFamily
            font.pixelSize: 13
            color: Theme.text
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
