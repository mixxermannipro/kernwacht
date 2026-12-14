"""Update-Verlauf: dnf5-Historie + eigene Ereignis-Logs (updates.jsonl)."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .util import UPDATE_LOG, run

HOME = Path.home()


_DNF5_ROW_RE = re.compile(
    r"^\s*(\d+)\s+(.+?)\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s+([A-Za-z,\s]+?)\s+(\d+)\s*$"
)


def parse_dnf5_history(text: str) -> list[dict]:
    """Zerlegt `dnf5 history list` in Transaktionen.

    Unterstützt sowohl das moderne dnf5-Tabellenformat:
      '91 dnf upgrade --refresh --assume 2026-12-06 06:51:14 E, I, U  26'
    als auch das ältere Pipe-Format:
      '12 | 01.12.2026 10:33 | Upgrade | glibc-2.42-...'
    """
    items = []
    for line in text.splitlines():
        if "|" in line:
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 3 and parts[0].isdigit():
                items.append({
                    "id": int(parts[0]),
                    "date": parts[1],
                    "action": parts[2],
                    "detail": parts[3] if len(parts) > 3 else "",
                    "count": 0,
                })
            continue
        m = _DNF5_ROW_RE.match(line)
        if m:
            items.append({
                "id": int(m.group(1)),
                "date": m.group(3).strip(),
                "action": m.group(4).strip(),
                "detail": m.group(2).strip(),
                "count": int(m.group(5)),
            })
    return items


def read_own_log(limit: int = 50) -> list[dict]:
    out = []
    try:
        lines = UPDATE_LOG.read_text(encoding="utf-8").splitlines()
        for line in lines[-limit:][::-1]:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass  # Bewusster Fallback: System-Verlauf nicht lesbar – nur die eigenen Einträge werden gezeigt
    return out


_DNF_ACTION_TITLES = {
    "Install": "Pakete installiert",
    "I": "Pakete installiert",
    "Upgrade": "Updates installiert",
    "U": "Updates installiert",
    "Erase": "Pakete entfernt",
    "E": "Pakete entfernt",
    "Reinstall": "Pakete neu installiert",
    "R": "Pakete neu installiert",
    "Downgrade": "Pakete zurückgestuft",
    "D": "Pakete zurückgestuft",
}

_OWN_LOG_TITLES = {
    "dnf-clean-packages": "Paket-Cache geleert",
    "dnf-autoremove": "Unbenutzte Pakete entfernt",
    "dnf-remove": "App-Paket entfernt",
    "journal-vacuum": "Systemprotokolle bereinigt",
    "trash": "Papierkorb geleert",
    "flatpak_unused": "Verwaiste Flatpak-Laufzeiten entfernt",
    "flatpak_uninstall": "Flatpak-App entfernt",
    "flatpak_install": "Flatpak-App installiert",
    "dnf-install": "Fedora-Paket installiert",
    "service-restart": "Systemdienst neu gestartet",
    "rm": "App-Reste entfernt",
    "Aufräumen": "Unbenutzte Pakete entfernt",
}


class HistoryService(QObject):
    timelineDone = Signal("QVariant")

    def timeline_async(self) -> None:
        """Lädt den Verlauf im Hintergrund (dnf5 history dauert zu lange für die UI)."""
        from .util import AsyncTask
        task = AsyncTask(self.timeline)
        task.signals.done.connect(self.timelineDone.emit)
        task.signals.error.connect(lambda _e: self.timelineDone.emit([]))
        self._timeline_task = task
        task.start()

    def timeline(self) -> list[dict]:
        """Vereinigte Timeline (neueste zuerst)."""
        events = []
        try:
            r = run(["dnf5", "history", "list"], timeout=60)
            if r.returncode == 0:
                for tx in parse_dnf5_history(r.stdout)[:30]:
                    ts = self._parse_date(tx["date"])
                    disp_date = datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M") if ts else tx["date"]
                    action = tx["action"]
                    title = _DNF_ACTION_TITLES.get(action)
                    if not title:
                        codes = [c.strip() for c in action.split(",") if c.strip()]
                        if "U" in codes:
                            title = "Systempakete aktualisiert"
                        elif "I" in codes:
                            title = "Pakete installiert"
                        elif "E" in codes:
                            title = "Pakete entfernt"
                        else:
                            title = f"Aktion: {action}"
                    events.append({
                        "ts": ts,
                        "date": disp_date,
                        "kind": "System",
                        "title": title,
                        "count": tx.get("count", 0),
                        "detail": tx["detail"][:120],
                    })
        except Exception:  # noqa: BLE001
            pass  # Bewusster Fallback: System-Verlauf nicht lesbar – nur die eigenen Einträge werden gezeigt
        for e in read_own_log():
            ts = e.get("ts", 0)
            src = e.get("source", "Unbekannt")
            title = e.get("title") or _OWN_LOG_TITLES.get(src, f"{src} aktualisiert")
            events.append({
                "ts": ts,
                "date": datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M") if ts else "–",
                "kind": "Kernwacht",
                "title": title,
                "count": e.get("count", 0),
                "detail": e.get("detail", ""),
            })
        events.sort(key=lambda e: -(e.get("ts") or 0))
        return events[:60]

    @staticmethod
    def _parse_date(s: str) -> int:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M"):
            try:
                return int(datetime.strptime(s, fmt).timestamp())
            except ValueError:
                continue
        return 0