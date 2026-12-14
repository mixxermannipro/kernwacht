import QtQuick
import QtQuick.Controls as Controls
import Kernwacht

// Abgerundetes Liquid-Glass-Kontextmenü im Apple-Stil.
Controls.Menu {
    id: root
    padding: 6

    background: Rectangle {
        implicitWidth: 210
        radius: 12
        color: Theme.glassSheetTop
        border.color: Theme.glassBorder
        border.width: 1
    }

    delegate: Controls.MenuItem {
        id: itemDelegate
        implicitWidth: 200
        implicitHeight: 32

        contentItem: Text {
            text: itemDelegate.text
            font.family: Theme.fontFamily
            font.pixelSize: 13
            color: itemDelegate.highlighted ? "#FFFFFF" : Theme.text
            verticalAlignment: Text.AlignVCenter
            leftPadding: 10
            rightPadding: 10
        }

        background: Rectangle {
            radius: 7
            color: itemDelegate.highlighted ? Theme.accent : "transparent"
            Behavior on color { ColorAnimation { duration: 100; easing.type: Easing.OutCubic } }
        }
    }
}
