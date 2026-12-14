import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import Kernwacht

// Schlankes Apple-Style Suchfeld mit Lupe und Clear-Button.
Rectangle {
    id: root
    property alias text: input.text
    property alias placeholderText: input.placeholderText
    signal textEdited(string text)

    function forceInputFocus() { input.forceActiveFocus() }

    implicitWidth: 260
    implicitHeight: 34
    radius: Theme.radiusSmall + 2
    color: Theme.surfaceGrouped
    border.color: input.activeFocus ? Theme.accent : Theme.hairlineEffective
    border.width: input.activeFocus ? 1.5 : 1
    Behavior on border.color { ColorAnimation { duration: 150; easing.type: Easing.OutCubic } }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 10
        anchors.rightMargin: 8
        spacing: 7

        Canvas {
            width: 14; height: 14
            onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                ctx.strokeStyle = Theme.subtext
                ctx.lineWidth = 1.6
                ctx.lineCap = "round"
                ctx.beginPath()
                ctx.arc(6, 6, 4.2, 0, Math.PI * 2)
                ctx.moveTo(9.2, 9.2)
                ctx.lineTo(12.6, 12.6)
                ctx.stroke()
            }
            Component.onCompleted: requestPaint()
        }

        Controls.TextField {
            id: input
            Layout.fillWidth: true
            Layout.fillHeight: true
            font.family: Theme.fontFamily
            font.pixelSize: 13
            color: Theme.text
            placeholderTextColor: Theme.subtext
            verticalAlignment: TextInput.AlignVCenter
            background: null
            padding: 0
            onTextChanged: root.textEdited(text)
        }

        Rectangle {
            visible: input.text.length > 0
            width: 18; height: 18; radius: 9
            color: clearMa.containsMouse ? Theme.surfaceHover : Theme.surfaceGrouped
            Text {
                anchors.centerIn: parent
                text: "×"
                font.pixelSize: 12
                color: Theme.subtext
            }
            MouseArea {
                id: clearMa
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: input.text = ""
            }
        }
    }
}
