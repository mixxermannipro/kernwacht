"""Autostart-Manager (wie macOS Anmeldeobjekte).

Liest ~/.config/autostart und /etc/xdg/autostart. Ein- und Ausschalten
erfolgt NUR über User-Overrides in ~/.config/autostart – Systemdateien
werden niemals verändert.
"""
from __future__ import annotations

import configparser
import re
from pathlib import Path

from PySide6.QtCore import QObject, Signal

HOME = Path.home()
USER_AUTOSTART = HOME / ".config" / "autostart"
SYSTEM_AUTOSTART = Path("/etc/xdg/autostart")


def _read_desktop(path: Path) -> dict | None:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            cp.read_string("[Desktop Entry]\n" + f.read())
        e = cp["Desktop Entry"]
        return {
            "name": e.get("Name", "").strip() or path.stem,
            "icon": e.get("Icon", "").strip(),
            "exec": e.get("Exec", "").strip(),
            "hidden": e.getboolean("Hidden", fallback=False),
            "enabled": e.get("X-GNOME-Autostart-enabled", "").lower() != "false",
            "path": str(path),
        }
    except (configparser.Error, OSError, KeyError):
        return None


def safe_filename(name: str) -> str:
    """Sicherer Dateiname für User-Overrides."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-")
    return (cleaned[:80] or "eintrag") + ".desktop"


class AutostartService(QObject):
    changed = Signal()

    def list(self) -> list[dict]:
        """Vereinigte Liste: User-Overrides gewinnen gegenüber Systemeinträgen."""
        entries: dict[str, dict] = {}
        for d, is_user in ((SYSTEM_AUTOSTART, False), (USER_AUTOSTART, True)):
            if not d.is_dir():
                continue
            for dp in sorted(d.glob("*.desktop")):
                info = _read_desktop(dp)
                if not info:
                    continue
                key = info["name"].lower()
                prev = entries.get(key)
                # User-Datei überschreibt System-Datei; bei zwei User-Dateien: neueste gewinnt alphabetisch
                if prev is None or (is_user and not prev["is_user"]) or \
                        (is_user == prev["is_user"] and str(dp) > prev["path"]):
                    info["is_user"] = is_user
                    info["source_file"] = str(dp)
                    entries[key] = info
        out = list(entries.values())
        out.sort(key=lambda e: (not e.get("enabled") or e.get("hidden"), e["name"].lower()))
        return out

    def set_enabled(self, entry: dict, enabled: bool) -> bool:
        """Schreibt ein User-Override. Systemdateien bleiben unangetastet."""
        USER_AUTOSTART.mkdir(parents=True, exist_ok=True)
        source = Path(entry["source_file"])
        target = source if source.parent == USER_AUTOSTART else USER_AUTOSTART / safe_filename(source.stem)
        self._write_override(source, enabled=enabled, target=target)
        self.changed.emit()
        return True

    def _write_override(self, source: Path, enabled: bool, target: Path | None = None) -> None:
        """Erzeugt/aktualisiert ~/.config/autostart/<name>.desktop als Kontrolle."""
        if target is None:
            target = USER_AUTOSTART / safe_filename(source.stem)
        lines = [
            "[Desktop Entry]",
            "Type=Application",
            "Hidden=false",
            f"X-GNOME-Autostart-enabled={'true' if enabled else 'false'}",
        ]
        # Exec/Name/Icon aus der Originaldatei übernehmen, damit KDE & UI alles behalten
        info = _read_desktop(source)
        if info:
            if info["exec"]:
                lines.append(f"Exec={info['exec']}")
            if info["icon"]:
                lines.append(f"Icon={info['icon']}")
            lines.append(f"Name={info['name']}")
        tmp = target.with_suffix(".tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tmp.replace(target)