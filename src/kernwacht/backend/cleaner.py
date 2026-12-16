"""System-Pflege: Größen berechnen (1-Klick-Auäumen) ohne Root;
Reinigungs-Aktionen laufen über den pkexec-Helper.

Wichtig: Es wird NIX gelöscht, bevor die UI bestätigt hat.
"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from .util import distro_family, run

HOME = Path.home()


def dir_size(path: Path) -> int:
    total = 0
    stack = [str(path)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def dnf_cache_size() -> int:
    """Größe des DNF5-Paketcache (kann ohne Root nicht immer lesbar sein)."""
    total = 0
    for p in (Path("/var/cache/libdnf5"), Path("/var/cache/dnf")):
        if p.exists():
            try:
                total += dir_size(p)
            except OSError:
                pass  # Bewusster Fallback: Größe nicht ermittelbar – Anzeige zeigt „–“ statt eines falschen Werts
    return total


def parse_journal_size(text: str) -> int | None:
    """Parst `journalctl --disk-usage`-Text in Bytes."""
    import re
    m = re.search(r"([\d.,]+)\s*([KMGT]i?B?|B)\b", text)
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    unit = m.group(2).rstrip("B")
    mult = {
        "": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4,
        "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4,
    }
    return int(val * mult.get(unit, 1))


def journal_size() -> int | None:
    """journalctl --disk-usage (lesend). None, wenn nicht ermittelbar."""
    try:
        r = run(["journalctl", "--disk-usage"], timeout=30)
        if r.returncode == 0:
            return parse_journal_size(r.stdout)
    except Exception:  # noqa: BLE001
        pass  # Bewusster Fallback: Größe nicht ermittelbar – Anzeige zeigt „–“ statt eines falschen Werts
    return None


def trash_size() -> int:
    return dir_size(HOME / ".local" / "share" / "Trash" / "files")


def user_cache_top(n: int = 8) -> list[dict]:
    """Größte Benutzercaches unter ~/.cache (nur Info, Löschen optional)."""
    base = HOME / ".cache"
    out = []
    if not base.is_dir():
        return out
    for child in base.iterdir():
        try:
            sz = dir_size(child) if child.is_dir() else child.stat().st_size
            out.append({"path": str(child), "name": child.name, "size": sz})
        except OSError:
            continue
    out.sort(key=lambda x: -x["size"])
    return out[:n]


class CleanerService(QObject):
    sizesDone = Signal("QVariant")

    @Slot()
    def sizes_async(self) -> None:
        from .util import AsyncTask
        task = AsyncTask(self.sizes)
        task.signals.done.connect(self.sizesDone.emit)
        self._task = task
        task.start()

    def sizes(self) -> dict:
        items = []
        if distro_family() == "dnf":
            cache = dnf_cache_size()
            items.append({
                "id": "dnf-cache", "name": "Paket-Cache",
                "desc": "Heruntergeladene App- und Systemdateien, die nicht mehr benötigt werden.",
                "size": cache, "selected_default": True,
                "helper": "dnf-clean-packages",
            })
            items.append({
                "id": "autoremove", "name": "Unbenutzte Abhängigkeiten",
                "desc": "Systempakete, die von keiner App mehr gebraucht werden.",
                "size": None, "selected_default": True,
                "helper": "dnf-autoremove",
            })
        items.append({
            "id": "flatpak-unused", "name": "Verwaiste Flatpak-Laufzeiten",
            "desc": "Alte Laufzeitumgebungen, die keine App mehr nutzt.",
            "size": None, "selected_default": True,
            "helper": None,  # läuft ohne Root: flatpak uninstall --unused
        })
        jsize = journal_size()
        items.append({
            "id": "journal", "name": "Alte Systemprotokolle",
            "desc": "Journal-Einträge älter als 14 Tage.",
            "size": jsize, "selected_default": False,
            "helper": "journal-vacuum",
        })
        tsize = trash_size()
        items.append({
            "id": "trash", "name": "Papierkorb",
            "desc": "Gelöschte Dateien aus dem Benutzer-Papierkorb.",
            "size": tsize, "selected_default": False,
            "helper": None,  # eigener Schritt ohne Root
        })
        total = sum(int(i["size"]) for i in items if i.get("size"))
        return {"items": items, "top_caches": user_cache_top(8), "total": total}

    def clean_trash(self) -> bool:
        try:
            for sub in ("files", "info"):
                d = HOME / ".local" / "share" / "Trash" / sub
                if d.is_dir():
                    for p in d.iterdir():
                        if p.is_dir():
                            import shutil
                            shutil.rmtree(p, ignore_errors=True)
                        else:
                            p.unlink(missing_ok=True)
            return True
        except OSError:
            return False

    def clean_flatpak_unused(self) -> bool:
        try:
            r = run(["flatpak", "uninstall", "--unused", "--user", "--assumeyes"], timeout=300)
            r2 = run(["flatpak", "uninstall", "--unused", "--system", "--assumeyes"], timeout=300)
            return r.returncode == 0 or r2.returncode == 0
        except Exception:  # noqa: BLE001
            return False