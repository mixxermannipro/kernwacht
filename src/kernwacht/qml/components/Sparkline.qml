import QtQuick
import Kernwacht

// Leichtgewichtiger Verlaufsgraph (Canvas) für CPU & Co. – keine Chart-Lib nötig.
Canvas {
    id: root
    property var values: []
    property color lineColor: Theme.accent
    property color fillColor: Qt.alpha(Theme.accent, 0.15)
    property real maxValue: 100

    onValuesChanged: requestPaint()
    onLineColorChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        var d = root.values
        if (!d || d.length < 2)
            return
        var w = width, h = height
        var n = d.length
        var step = w / (n - 1)
        var max = Math.max(root.maxValue, 1)
        // Fläche
        ctx.beginPath()
        ctx.moveTo(0, h)
        for (var i = 0; i < n; ++i) {
            var x = i * step
            var y = h - Math.min(1, d[i] / max) * (h - 2) - 1
            ctx.lineTo(x, y)
        }
        ctx.lineTo(w, h)
        ctx.closePath()
        ctx.fillStyle = root.fillColor
        ctx.fill()
        // Linie
        ctx.beginPath()
        for (var j = 0; j < n; ++j) {
            var x2 = j * step
            var y2 = h - Math.min(1, d[j] / max) * (h - 2) - 1
            if (j === 0) ctx.moveTo(x2, y2)
            else ctx.lineTo(x2, y2)
        }
        ctx.strokeStyle = root.lineColor
        ctx.lineWidth = 1.6
        ctx.stroke()
    }
}