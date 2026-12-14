import QtQuick
import Kernwacht

// Einheitliche, extrem schlanke Vektor-Icons im Apple-SF-Stil (1.8 px Linien).
Canvas {
    id: root
    property string name: "updates"
    property color color: Theme.text

    implicitWidth: 18
    implicitHeight: 18
    width: 18
    height: 18

    onNameChanged: requestPaint()
    onColorChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        var s = Math.min(width, height) / 18.0
        ctx.save()
        ctx.scale(s, s)
        ctx.strokeStyle = root.color
        ctx.fillStyle = root.color
        ctx.lineWidth = 1.65
        ctx.lineCap = "round"
        ctx.lineJoin = "round"

        if (root.name === "updates") {
            // Kreispfeil + Download-Impuls
            ctx.beginPath()
            ctx.arc(9, 9, 6.2, -Math.PI * 0.72, Math.PI * 0.85, false)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(9, 5.4)
            ctx.lineTo(9, 11.4)
            ctx.moveTo(6.6, 9.2)
            ctx.lineTo(9, 11.6)
            ctx.lineTo(11.4, 9.2)
            ctx.stroke()
            // Pfeilspitze am Bogenende
            ctx.beginPath()
            ctx.moveTo(4.2, 4.1)
            ctx.lineTo(4.3, 6.8)
            ctx.lineTo(6.9, 6.2)
            ctx.stroke()
        } else if (root.name === "apps") {
            // 2x2 abgerundete Kacheln (App-Grid)
            var coords = [[2.5, 2.5], [10.3, 2.5], [2.5, 10.3], [10.3, 10.3]]
            for (var i = 0; i < coords.length; i++) {
                ctx.beginPath()
                ctx.roundedRect(coords[i][0], coords[i][1], 5.2, 5.2, 1.6, 1.6)
                ctx.stroke()
            }
        } else if (root.name === "resources") {
            // Puls-Kurve (Kernwacht-Logo)
            ctx.beginPath()
            ctx.roundedRect(2.2, 3.0, 13.6, 12.0, 3.2, 3.2)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(4.0, 9.2)
            ctx.lineTo(6.3, 9.2)
            ctx.lineTo(7.8, 5.6)
            ctx.lineTo(10.0, 12.4)
            ctx.lineTo(11.6, 8.2)
            ctx.lineTo(12.4, 9.2)
            ctx.lineTo(14.0, 9.2)
            ctx.stroke()
        } else if (root.name === "care") {
            // Glanz-Stern / Systempflege
            ctx.beginPath()
            ctx.moveTo(9.0, 2.2)
            ctx.quadraticCurveTo(9.5, 8.5, 15.8, 9.0)
            ctx.quadraticCurveTo(9.5, 9.5, 9.0, 15.8)
            ctx.quadraticCurveTo(8.5, 9.5, 2.2, 9.0)
            ctx.quadraticCurveTo(8.5, 8.5, 9.0, 2.2)
            ctx.closePath()
            ctx.stroke()
            ctx.beginPath()
            ctx.arc(14.2, 4.0, 1.0, 0, Math.PI * 2)
            ctx.fill()
        } else if (root.name === "settings") {
            // 2 saubere Regler (macOS Einstellungen)
            ctx.beginPath()
            ctx.moveTo(2.5, 5.5); ctx.lineTo(5.5, 5.5)
            ctx.moveTo(9.5, 5.5); ctx.lineTo(15.5, 5.5)
            ctx.moveTo(2.5, 12.5); ctx.lineTo(10.0, 12.5)
            ctx.moveTo(14.0, 12.5); ctx.lineTo(15.5, 12.5)
            ctx.stroke()
            ctx.beginPath()
            ctx.arc(7.5, 5.5, 2.0, 0, Math.PI * 2)
            ctx.stroke()
            ctx.beginPath()
            ctx.arc(12.0, 12.5, 2.0, 0, Math.PI * 2)
            ctx.stroke()
        } else if (root.name === "today") {
            // Sonne (Heute / Startseite)
            ctx.beginPath()
            ctx.arc(9, 9, 3.4, 0, Math.PI * 2)
            ctx.stroke()
            var rays = 8
            for (var r = 0; r < rays; r++) {
                var a = (Math.PI * 2 * r) / rays
                ctx.beginPath()
                ctx.moveTo(9 + Math.cos(a) * 5.4, 9 + Math.sin(a) * 5.4)
                ctx.lineTo(9 + Math.cos(a) * 7.2, 9 + Math.sin(a) * 7.2)
                ctx.stroke()
            }
        } else if (root.name === "activity" || root.name === "task") {
            // Herzschlag-Puls ohne Rahmen (Laufend / Aktivität)
            ctx.beginPath()
            ctx.moveTo(1.8, 9.0)
            ctx.lineTo(5.2, 9.0)
            ctx.lineTo(7.0, 4.8)
            ctx.lineTo(9.8, 13.2)
            ctx.lineTo(11.6, 7.6)
            ctx.lineTo(12.8, 9.0)
            ctx.lineTo(16.2, 9.0)
            ctx.stroke()
        } else if (root.name === "checkcircle") {
            // Kreis mit Häkchen (Übersicht, Prototyp: circle + check)
            ctx.beginPath()
            ctx.arc(9, 9, 6.75, 0, Math.PI * 2)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(6.6, 9.3)
            ctx.lineTo(8.175, 10.875)
            ctx.lineTo(11.475, 7.425)
            ctx.stroke()
        }
        ctx.restore()
    }
}
