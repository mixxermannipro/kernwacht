pragma Singleton
import QtQuick

// Design-Sprache „Kernwacht": ruhiger dunkler Content-Layer (#090C12)
// mit dezenten Ambient-Lichtern + schwebender Liquid-Glass-Control-Layer.
// Animationen zentral hier: federnde Springs (Pressen 5.5/0.30, Linsen 4.2/0.34).
// Bei „Reduzierte Bewegung" werden alle Springs kritisch gedämpft und
// Overshoot-Kurven durch ruhige 120-ms-Fades ersetzt.
QtObject {
    id: root

    // "dark" (Standard) | "light" | "system"
    property string mode: "dark"
    property bool reduceTransparency: false
    property bool reduceMotion: false

    readonly property bool dark: mode === "dark"
        || (mode === "system" && Qt.styleHints.colorScheme === Qt.Dark)

    // ==================================================================
    // Content-Oberflächen
    // ==================================================================
    readonly property color darkBg: "#090C12"
    readonly property color lightBg: "#F2F3F7"
    readonly property color bg: dark ? darkBg : lightBg

    // Karten/Listen: transluzentes Glas-Fill (hochperformant, kein Live-Blur nötig)
    readonly property color surfaceGrouped: dark ? Qt.rgba(1, 1, 1, 0.045) : Qt.rgba(1, 1, 1, 0.82)
    readonly property color surfaceHover: dark ? Qt.rgba(1, 1, 1, 0.085) : Qt.rgba(0, 0, 0, 0.045)
    readonly property color surfaceElevated: dark ? Qt.rgba(28, 31, 42, 0.92) : Qt.rgba(1, 1, 1, 0.96)

    readonly property color hairline: dark ? Qt.rgba(1, 1, 1, 0.075) : Qt.rgba(0, 0, 0, 0.08)
    readonly property color hairlineStrong: dark ? Qt.rgba(1, 1, 1, 0.13) : Qt.rgba(0, 0, 0, 0.13)
    readonly property color hairlineEffective: reduceTransparency
        ? (dark ? Qt.rgba(1, 1, 1, 0.12) : Qt.rgba(0, 0, 0, 0.15))
        : hairline

    // ==================================================================
    // Typografie-Farben (WCAG-AA in Hell und Dunkel)
    // ==================================================================
    readonly property color textPrimary: dark ? "#F5F6F8" : "#191B20"
    readonly property color textSecondary: dark ? "#A7ABB8" : "#565C66"
    readonly property color textTertiary: dark ? "#7C8291" : "#8A9099"
    readonly property color text: textPrimary
    readonly property color subtext: textSecondary

    // ==================================================================
    // Akzente
    // ==================================================================
    readonly property color accent: "#0A84FF"
    readonly property color accentHover: "#2A96FF"
    readonly property color accentText: "#FFFFFF"
    readonly property color ok: "#32D74B"
    readonly property color warn: "#FFD60A"
    readonly property color danger: "#FF453A"
    readonly property color teal: "#64D2FF"
    readonly property color indigo: "#7D7AFF"
    readonly property color ambientBlue: Qt.rgba(56, 120, 255, 0.20)
    readonly property color ambientIndigo: Qt.rgba(99, 82, 255, 0.16)
    readonly property color ambientCyan: Qt.rgba(45, 212, 255, 0.10)

    // ==================================================================
    // Liquid Glass (Sidebar, Sheets, Toasts, Hero – echte Hintergrund-Unschärfe
    // über QtQuick.Effects MultiEffect in GlassSurface, blurMax konstant 32)
    // ==================================================================
    readonly property color glassFillTop: reduceTransparency
        ? (dark ? "#1B1E27" : "#FFFFFF")
        : (dark ? Qt.rgba(38, 41, 53, 0.66) : Qt.rgba(1, 1, 1, 0.76))
    readonly property color glassFillBottom: reduceTransparency
        ? (dark ? "#14161D" : "#F4F4F8")
        : (dark ? Qt.rgba(18, 20, 27, 0.60) : Qt.rgba(1, 1, 1, 0.66))
    readonly property color glassSheetTop: reduceTransparency
        ? (dark ? "#1C1F28" : "#FFFFFF")
        : (dark ? Qt.rgba(36, 39, 50, 0.88) : Qt.rgba(1, 1, 1, 0.92))
    readonly property color glassSheetBottom: reduceTransparency
        ? (dark ? "#15171F" : "#FAFAFC")
        : (dark ? Qt.rgba(16, 18, 24, 0.86) : Qt.rgba(1, 1, 1, 0.88))
    readonly property color glassRim: reduceTransparency
        ? (dark ? Qt.rgba(1, 1, 1, 0.10) : Qt.rgba(0, 0, 0, 0.06))
        : Qt.rgba(1, 1, 1, 0.26)
    readonly property color glassSpecular: glassRim
    readonly property color glassBorder: reduceTransparency
        ? (dark ? Qt.rgba(1, 1, 1, 0.17) : Qt.rgba(0, 0, 0, 0.12))
        : Qt.rgba(1, 1, 1, 0.14)
    readonly property color glassEdge: glassBorder
    readonly property color glassGlow: Qt.rgba(10, 132, 255, 0.16)
    readonly property color glassTinted: dark ? Qt.rgba(34, 37, 48, 0.78) : Qt.rgba(1, 1, 1, 0.86)
    readonly property color glassSurface: dark ? Qt.rgba(24, 26, 34, 0.88) : Qt.rgba(1, 1, 1, 0.88)
    readonly property color glassSidebar: glassSurface
    readonly property color glass: surfaceGrouped

    readonly property color navLens: reduceTransparency
        ? (dark ? "#2B2F3B" : "#E3E5EB")
        : Qt.rgba(10, 132, 255, 0.18)
    readonly property color navLensBorder: reduceTransparency
        ? Qt.transparent
        : Qt.rgba(10, 132, 255, 0.34)
    readonly property color segLens: reduceTransparency
        ? (dark ? "#333847" : "#D9DCE3")
        : Qt.rgba(1, 1, 1, 0.11)
    readonly property color segLensBorder: reduceTransparency
        ? Qt.transparent
        : Qt.rgba(1, 1, 1, 0.15)

    // ==================================================================
    // Radien & Layout
    // ==================================================================
    readonly property int radiusSidebar: 22
    readonly property int radiusNavItem: 12
    readonly property int radiusGroup: 18
    readonly property int radiusSheet: 24
    readonly property int radiusPill: 999
    readonly property int radius: 18
    readonly property int radiusSmall: 12
    readonly property int radiusLarge: 22
    readonly property int spacing: 12
    readonly property int sidebarWidth: 238
    readonly property int shellMargin: 12

    // ==================================================================
    // Motion (zentral). Reduced Motion: 120 ms, keine Overshoots, Springs
    // kritisch gedämpft (damping 1.0 → kein Federn).
    // ==================================================================
    readonly property int animMs: reduceMotion ? 120 : 300
    readonly property int animFastMs: reduceMotion ? 120 : 170
    readonly property int animSlowMs: reduceMotion ? 120 : 460
    readonly property int easingSpring: Easing.OutCubic
    readonly property int easingBouncy: reduceMotion ? Easing.OutCubic : Easing.OutBack
    readonly property int easingFade: Easing.OutCubic

    // Press-Feedback (Buttons, Karten)
    readonly property real springPress: 5.5
    readonly property real springPressDamping: reduceMotion ? 1.0 : 0.30
    readonly property real springEpsilon: 0.004
    // Gleitende Linsen (Sidebar, Segmented Controls)
    readonly property real springLens: 4.2
    readonly property real springLensDamping: reduceMotion ? 1.0 : 0.34

    // ==================================================================
    // Typografie
    // ==================================================================
    readonly property string fontFamily: "'Plus Jakarta Sans', 'Inter', 'Noto Sans', sans-serif"
    readonly property string monoFamily: "'JetBrains Mono', monospace"
    readonly property real monoSize: 11.5
}
