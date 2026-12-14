import QtQuick
import QtQuick.Layouts
import Kernwacht

// Abgerundete Glas-Karte: transluzentes Fill mit 1-px-Specular-Rim oben,
// dezentem Glanzverlauf und weicher Kontur. Für lange Listen ist das
// bewusst das hochperformante Fill-Modell (kein Live-Blur pro Zeile).
Rectangle {
    id: root
    implicitWidth: col.implicitWidth + col.anchors.margins * 2
    implicitHeight: col.implicitHeight + col.anchors.margins * 2
    radius: Theme.radius
    property bool glass: false
    gradient: Gradient {
        GradientStop { position: 0.0; color: root.glass ? Theme.glassFillTop : Theme.surfaceGrouped }
        GradientStop { position: 0.35; color: root.glass ? Theme.glassFillBottom : Theme.surfaceGrouped }
        GradientStop { position: 1.0; color: root.glass ? Theme.glassFillBottom : Theme.surfaceGrouped }
    }
    border.color: root.glass ? Theme.glassBorder : Theme.hairlineEffective
    border.width: 1
    Behavior on border.color { ColorAnimation { duration: Theme.animMs; easing.type: Theme.easingSpring } }

    // Oberer Glanzverlauf (subtil)
    Rectangle {
        anchors.fill: parent
        radius: parent.radius
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.glassRim }
            GradientStop { position: 0.18; color: "transparent" }
        }
        opacity: 0.35
    }

    // Lichtkante oben (Specular Rim)
    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.leftMargin: Theme.radius
        anchors.rightMargin: Theme.radius
        anchors.topMargin: 1
        height: 1
        color: Theme.glassSpecular
        opacity: 0.7
    }

    default property alias content: col.data
    property alias contentSpacing: col.spacing
    property alias contentMargins: col.anchors.margins

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: 16
        spacing: 8
    }
}
