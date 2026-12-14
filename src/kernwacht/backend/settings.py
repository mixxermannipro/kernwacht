"""Einstellungen + ultraleichter Hintergrund-Check.

Der Hintergrund-Check läuft AUSSCHLIESSLICH über einen systemd --user Timer
(Oneshot-Skript, beendet sich sofort nach der Prüfung). Kein Dauerdienst.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from .util import CONFIG_FILE, LAST_CHECK_FILE, ensure_dirs, load_json, save_json

HOME = Path.home()
USER_SYSTEMD = HOME / ".config" / "systemd" / "user"
SERVICE_NAME = "kernwacht-check.service"
TIMER_NAME = "kernwacht-check.timer"

REFRESH_RATES = {"eco": 2500, "standard": 1500, "fast": 1500}
# Intervall-Schlüssel → systemd OnCalendar (None = kein Hintergrund-Timer)
INTERVAL_CALENDARS = {
    "12h": "*-*-* 00,12:00:00",
    "24h": "daily",
    "daily": "daily",
    "weekly": "weekly",
    "manual": None,
}
INTERVAL_HOURS = {"12h": 12, "24h": 24, "daily": 24, "weekly": 168, "manual": 0}

_DEFAULTS = {
    "auto_check": True,               # Beim Start nach Updates suchen
    "interval": "24h",                # Alt-Schlüssel (Kompatibilität)
    "background_interval": "daily",   # daily | weekly | manual
    "notifications": True,            # Desktop-Benachrichtigung bei Updates
    "theme": "dark",                  # dark (Standard) | light | system
    "refresh": "standard",            # eco | standard
    "reduce_transparency": False,
    "reduce_motion": False,           # Reduzierte Bewegung
}


class SettingsService(QObject):
    changed = Signal()
    timerStateChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        ensure_dirs()
        saved = load_json(CONFIG_FILE, {})
        if not isinstance(saved, dict):
            saved = {}
        self._cfg = {**_DEFAULTS, **saved}
        # Neue Schlüssel mit Standardwerten nachtragen (z. B. theme=dark bei Neuinstallation)
        for key, val in _DEFAULTS.items():
            self._cfg.setdefault(key, val)

    # -- Werte ---------------------------------------------------------------
    def get(self, key: str, default=None):
        return self._cfg.get(key, default)

    @Slot(str, result="QVariant")
    def value(self, key: str):
        return self._cfg.get(key)

    @Slot(str, "QVariant")
    def set(self, key: str, val) -> None:
        self._cfg[key] = val
        save_json(CONFIG_FILE, self._cfg)
        self.changed.emit()
        if key in ("auto_check", "interval", "background_interval"):
            self.apply_background_check()

    @property
    def refresh_ms(self) -> int:
        return REFRESH_RATES.get(self._cfg.get("refresh", "standard"), 1500)

    @property
    def theme(self) -> str:
        return self._cfg.get("theme", "dark")

    @property
    def background_interval(self) -> str:
        key = self._cfg.get("background_interval") or self._cfg.get("interval", "daily")
        return key if key in INTERVAL_CALENDARS else "daily"

    # -- Hintergrund-Check (systemd --user) ----------------------------------
    def _service_path(self) -> Path:
        return USER_SYSTEMD / SERVICE_NAME

    def _timer_path(self) -> Path:
        return USER_SYSTEMD / TIMER_NAME

    def _pythonpath(self) -> str:
        # Installierter Pfad hat Vorrang, sonst das Projekt-src-Verzeichnis
        inst = HOME / ".local" / "share" / "kernwacht"
        if (inst / "kernwacht" / "main.py").exists():
            return str(inst)
        return str(Path(__file__).resolve().parent.parent.parent)

    def apply_background_check(self) -> None:
        """Timer ein-/ausschalten. Nur User-Ebene, keine Root-Rechte."""
        interval_key = self.background_interval
        calendar = INTERVAL_CALENDARS.get(interval_key, "daily")
        if calendar is None:
            self._disable_timer()
            return
        USER_SYSTEMD.mkdir(parents=True, exist_ok=True)
        py = self._pythonpath()
        oneshot = HOME / ".local" / "share" / "kernwacht" / "kernwacht-check.py"
        if not oneshot.exists():
            oneshot = Path(__file__).resolve().parent.parent / "data" / "kernwacht-check.py"
        python_bin = "/usr/bin/python3"
        venv_python = HOME / ".local" / "share" / "kernwacht" / ".venv" / "bin" / "python"
        # Der Timer braucht PySide6 des Updaters – venv bevorzugen, falls vorhanden.
        if venv_python.exists():
            python_bin = str(venv_python)
        self._service_path().write_text(
            "[Unit]\nDescription=Kernwacht: Update-Prüfung\n"
            f"[Service]\nType=oneshot\nExecStart={python_bin} {oneshot}\n"
            f"Environment=PYTHONPATH={py}\n",
            encoding="utf-8")
        self._timer_path().write_text(
            "[Unit]\nDescription=Kernwacht: regelmäßige Update-Prüfung\n"
            f"[Timer]\nOnCalendar={calendar}\n"
            "Persistent=true\n[Install]\nWantedBy=timers.target\n",
            encoding="utf-8")
        try:
            subprocess.run(["systemctl", "--user", "daemon-reload"],
                           capture_output=True, timeout=15, check=False)
            subprocess.run(["systemctl", "--user", "enable", "--now", TIMER_NAME],
                           capture_output=True, timeout=15, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.timerStateChanged.emit()

    def _disable_timer(self) -> None:
        try:
            subprocess.run(["systemctl", "--user", "disable", "--now", TIMER_NAME],
                           capture_output=True, timeout=15, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.timerStateChanged.emit()

    @Slot(result=bool)
    def timer_active(self) -> bool:
        try:
            r = subprocess.run(["systemctl", "--user", "is-active", TIMER_NAME],
                               capture_output=True, text=True, timeout=10, check=False)
            return r.stdout.strip() == "active"
        except (OSError, subprocess.TimeoutExpired):
            return False

    @Slot(result="QVariant")
    def last_check(self) -> dict:
        return load_json(LAST_CHECK_FILE, {})
