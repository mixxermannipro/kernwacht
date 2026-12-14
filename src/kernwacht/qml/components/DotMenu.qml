import QtQuick
import QtQuick.Controls as Controls
import Kernwacht

// Drei-Punkte-Menü (•••) im Apple-Stil: sauberes Popup mit sanftem Schatten.
Item {
    id: root
    implicitWidth: 26
    implicitHeight: 26

    default property alias content: menu.contentData
    property alias menu: menu

    Rectangle {
        id: bgRect
        anchors.fill: parent
        radius: height / 2
        color: ma.containsMouse ? Theme.surfaceHover : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.animMs } }
    }

    Text {
        anchors.centerIn: parent
        text: "•••"
        font.pixelSize: 13
        font.letterSpacing: 1
        color: Theme.subtext
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: menu.popup()
    }

    AppleMenu {
        id: menu
        // Inhalte werden von außen über die default-Property reingereicht
    }
}