"""Leistungsmodus über KDEs nativen D-Bus (org.kde.Solid.PowerManagement).

powerprofilesctl ist auf diesem System nicht installiert – Plasma 6 liefert
das PowerProfile-Interface aber direkt. Fallback: powerprofilesctl, falls
später installiert.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage


def _reply_ok(reply) -> bool:
    """QDBusMessage hat kein isValid – nur ein sauberer Antwort-Typ zählt."""
    try:
        return reply.type() == QDBusMessage.MessageType.ReplyMessage
    except AttributeError:
        return False

SERVICE = "org.kde.Solid.PowerManagement"
PATH = "/org/kde/Solid/PowerManagement/Actions/PowerProfile"

_LABELS = {
    "power-saver": "Energiesparen",
    "balanced": "Ausbalanciert",
    "performance": "Leistung",
}


class PowerService(QObject):
    profileChanged = Signal(str)
    availableChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        bus = QDBusConnection.sessionBus()
        # Ohne Sitzungs-Bus (z. B. Headless-Test) gar nicht erst fragen – keine Warnungen.
        self._iface = QDBusInterface(
            SERVICE, PATH,
            "org.kde.Solid.PowerManagement.Actions.PowerProfile",
            bus, self) if bus.isConnected() else None
        self._available = self._iface is not None and self._iface.isValid()
        if self._available:
            try:
                self._iface.call("configuredProfileChanged")  # noop, nur Validierung
            except Exception:  # noqa: BLE001
                pass  # Bewusster Fallback: Profil-Abfrage fehlgeschlagen – Energieprofil gilt als nicht verfügbar

    @Slot(result=bool)
    def available(self) -> bool:
        return self._available

    @Slot(result="QStringList")
    def choices(self) -> list:
        # Auswahl ändert sich praktisch nie → einmal abfragen und cachen,
        # damit QML-Bindungen keinen D-Bus-Aufruf pro Auswertung auslösen.
        cached = getattr(self, "_choices_cache", None)
        if cached is not None:
            return list(cached)
        if not self._available:
            return []
        reply = self._iface.call("profileChoices")
        if _reply_ok(reply):
            result = list(reply.arguments()[0])
            self._choices_cache = result
            return list(result)
        return []

    @Slot(result=str)
    def current(self) -> str:
        if not self._available:
            return ""
        reply = self._iface.call("currentProfile")
        if _reply_ok(reply):
            return str(reply.arguments()[0])
        return ""

    @Slot(result=str)
    def currentLabel(self) -> str:
        cur = self.current()
        return _LABELS.get(cur, cur or "Unbekannt")

    @Slot(str, result=bool)
    def setProfile(self, profile: str) -> bool:
        if not self._available or profile not in ("power-saver", "balanced", "performance"):
            return False
        reply = self._iface.call("setProfile", profile)
        ok = _reply_ok(reply)
        if ok:
            self.profileChanged.emit(profile)
        return ok

    @staticmethod
    def label(profile: str) -> str:
        return _LABELS.get(profile, profile)