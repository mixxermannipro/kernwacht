import QtQuick
import QtQuick.Controls as Controls
import Kernwacht

// Zentriertes Liquid-Glass-Bestätigungs-Sheet: weiches Scale-In (0.94 → 1.0),
// gedimmter Hintergrund, abgerundete Glas-Fläche mit Lichtkante.
Controls.Dialog {
    id: root
    modal: true
    padding: 20
    closePolicy: Controls.Popup.CloseOnEscape | Controls.Popup.CloseOnPressOutside
    anchors.centerIn: Controls.Overlay.overlay
    width: Math.min(480, parent ? parent.width - 80 : 480)

    enter: Transition {
        NumberAnimation { property: "scale"; from: Theme.reduceMotion ? 1.0 : 0.94; to: 1.0;
            duration: Theme.animMs; easing.type: Theme.easingBouncy }
        NumberAnimation { property: "opacity"; from: 0.0; to: 1.0;
            duration: Theme.animFastMs; easing.type: Theme.easingFade }
    }
    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1.0; to: 0.0;
            duration: Theme.animFastMs; easing.type: Theme.easingFade }
    }

    background: Rectangle {
        radius: Theme.radiusSheet
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.glassSheetTop }
            GradientStop { position: 1.0; color: Theme.glassSheetBottom }
        }
        border.color: Theme.glassBorder
        border.width: 1
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: 24
            anchors.rightMargin: 24
            anchors.topMargin: 1
            height: 1
            color: Theme.glassRim
        }
    }

}
