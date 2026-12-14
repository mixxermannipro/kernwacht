"""App-Verwaltung: Inventory aus Flatpak + Desktop-Dateien, Icon-/Paket-Zuordnung,
Schutz kritischer Pakete, Restdaten-Erkennung und sichere Deinstallations-Vorschau."""
from __future__ import annotations

import configparser
import re
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Property, Signal, Slot

from .util import (PROTECTED_PACKAGES, run, valid_pkg_name)

HOME = Path.home()
DESKTOP_DIRS = [Path("/usr/share/applications"), Path("~/.local/share/applications").expanduser()]
RESIDUE_DIRS = ["~/.config", "~/.cache", "~/.local/share"]

# Namen, die nie einem Nutzer-showcase als App gelten sollen
_HIDE_NAME_PATTERNS = ("*.desktop",)


# Kern-Desktop- & System-Apps, deren Entfernung das System oder die Bedienbarkeit zerstört.
_CRITICAL_DESKTOP_PKGS = {
    "plasma-desktop", "plasma-workspace", "plasma-systemsettings", "plasma-drkonqi",
    "plasma-discover", "plasma-systemmonitor", "dolphin", "konsole", "kwin",
    "kwin-wayland", "sddm", "firewall-config", "firewalld", "setroubleshoot",
    "kwalletmanager5", "im-chooser", "kinfocenter", "kmenuedit", "khelpcenter",
    "gnome-abrt", "polkit-kde", "xdg-desktop-portal",
}


def classify_app_safety(app: dict) -> tuple[str, str]:
    """Stuft eine installierte App als 'safe' (Grün) oder 'critical' (Rot) ein."""
    source = app.get("source", "")
    app_id = str(app.get("id", "")).lower()
    name_low = str(app.get("name", "")).lower()
    pkg = app.get("pkg")

    if app_id == "kernwacht" or name_low == "kernwacht":
        return ("critical", "Das ist Kernwacht selbst – nicht über die App löschen.")
    if source == "Flatpak":
        return ("safe", "Isolierte Flatpak-App – kann jederzeit sicher entfernt werden.")
    if source == "Lokal":
        return ("safe", "Lokale Anwendung – kann sicher entfernt werden.")
    if not pkg:
        return ("critical", "Kein zugehöriges Paket erkannt – zur Sicherheit geschützt.")
    if protected_hit(pkg):
        return ("critical", f"Systemkritisches Kernpaket ({pkg}) – Entfernen beschädigt das System.")
    low_pkg = pkg.lower()
    if low_pkg in _CRITICAL_DESKTOP_PKGS or low_pkg.startswith(("plasma-", "kf6-", "kde-settings")):
        return ("critical", f"Wichtige System- oder Desktop-Komponente ({pkg}) – nicht löschen.")
    return ("safe", f"Normale Anwendung ({pkg}) – kann sicher mit Abhängigkeiten entfernt werden.")


_NATIVE_PREFERRED_KEYWORDS = (
    "ffmpeg", "codec", "driver", "mesa", "nvidia", "gamemode", "mangohud",
    "brave-browser", "google-chrome", "code", "git", "neovim", "vim", "htop",
    "btop", "tmux", "zsh", "python3", "gcc", "cmake", "docker", "podman",
)


def recommend_store_items(items: list[dict], query: str = "") -> list[dict]:
    """Bewertet Suchtreffer dynamisch (Flathub vs. Fedora-Flatpak vs. RPM Fusion vs. Fedora)
    und markiert die sinnvollste Installationsquelle für Fedora."""
    q_low = (query or "").strip().lower()
    has_flathub = any(i.get("source") == "Flatpak" and i.get("remote") == "flathub" for i in items)
    prefer_native = any(k in q_low for k in _NATIVE_PREFERRED_KEYWORDS)

    scored: list[tuple[tuple, dict]] = []
    for raw in items:
        it = dict(raw)
        src = it.get("source", "")
        remote = str(it.get("remote", "")).lower()
        name_low = str(it.get("name", "")).lower()
        app_low = str(it.get("app_id", "")).lower()
        desc_low = str(it.get("desc", "")).lower()

        is_plugin = (".plugin." in app_low or "plugin" in name_low or "extension" in name_low
                     or "runtime" in name_low or "theme" in name_low)
        exact = 0 if (name_low == q_low or app_low == q_low or app_low.endswith("." + q_low)) else (
            1 if (name_low.startswith(q_low) or q_low in name_low) else 2
        )

        # Format-Lesbarkeit + Empfehlungs-Score berechnen
        is_rpmfusion = "rpmfusion" in remote
        is_vendor_repo = remote in ("brave-browser", "code", "google-chrome") or remote.startswith("copr:")
        is_cli_or_lib = any(w in desc_low for w in ("command-line", "library", "binding", "development", "codec", "driver"))

        if src == "Flatpak":
            if remote == "flathub":
                it["format_label"] = "Flatpak · Flathub"
                fmt_rank = 2 if (prefer_native or is_cli_or_lib) else 0
                it["hint"] = "Isoliert, aktuell & inkl. aller Codecs (Flathub)."
            else:
                it["format_label"] = f"Flatpak · {it.get('remote', 'fedora')}"
                fmt_rank = 4
                it["hint"] = "Fedora-Flatpak (oft älter oder mit weniger Codecs als Flathub)."
        else:
            if is_rpmfusion:
                it["format_label"] = "RPM Fusion (Nativ)"
                fmt_rank = 0 if (prefer_native or is_cli_or_lib or not has_flathub) else 1
                it["hint"] = "Natives Systempaket mit Multimedia-/Treiber-Unterstützung (RPM Fusion)."
            elif is_vendor_repo:
                it["format_label"] = f"Hersteller-Paket ({it.get('remote')})"
                fmt_rank = 0
                it["hint"] = "Offizielles natives Paket direkt vom Anbieter."
            else:
                it["format_label"] = "Fedora (Nativ)"
                fmt_rank = 0 if (prefer_native or is_cli_or_lib or not has_flathub) else 2
                it["hint"] = "Natives Paket aus den offiziellen Fedora-Quellen."

        it["recommended"] = False
        it["recommend_reason"] = ""
        score = (1 if is_plugin else 0, exact, fmt_rank, len(name_low), name_low)
        scored.append((score, it))

    scored.sort(key=lambda pair: pair[0])
    out = [pair[1] for pair in scored]
    if out:
        best = out[0]
        best["recommended"] = True
        if best["source"] == "Flatpak" and best.get("remote") == "flathub":
            best["recommend_reason"] = "Empfohlen für dein Fedora-System: Sauber isoliert, aktuell & inkl. Codecs (Flathub)."
        elif "RPM Fusion" in best.get("format_label", ""):
            best["recommend_reason"] = "Empfohlen für dein Fedora-System: Natives RPM-Fusion-Paket mit voller Systemintegration."
        elif "Hersteller" in best.get("format_label", ""):
            best["recommend_reason"] = "Empfohlen für dein Fedora-System: Offizielle native Anbieter-Quelle."
        else:
            best["recommend_reason"] = "Empfohlen für dein Fedora-System: Direktes natives Fedora-Paket."
    return out


def parse_flatpak_search(text: str, installed_ids: set[str] | None = None) -> list[dict]:
    """Parst `flatpak search --columns=application,name,description,version,remotes`."""
    installed_ids = installed_ids or set()
    items: list[dict] = []
    seen: set[str] = set()
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) < 2 or not f[0].strip():
            continue
        app_id = f[0].strip()
        if "." not in app_id or app_id in seen:
            continue
        seen.add(app_id)
        name = f[1].strip() or app_id
        desc = f[2].strip() if len(f) > 2 else ""
        ver = f[3].strip() if len(f) > 3 else ""
        remotes_raw = f[4].strip() if len(f) > 4 else "flathub"
        remotes = [r.strip() for r in remotes_raw.split(",") if r.strip()]
        remote = "flathub" if "flathub" in remotes else (remotes[0] if remotes else "flathub")
        items.append({
            "id": app_id,
            "app_id": app_id,
            "name": name,
            "desc": desc,
            "version": ver,
            "source": "Flatpak",
            "remote": remote,
            "installed": app_id in installed_ids,
        })
    items.sort(key=lambda it: (
        1 if ".plugin." in it["app_id"].lower() or "plugin" in it["name"].lower() else 0,
        0 if it["remote"] == "flathub" else 1,
        len(it["name"]),
        it["name"].lower(),
    ))
    return items


def parse_dnf_search(text: str, installed_pkgs: set[str] | None = None, query: str = "") -> list[dict]:
    """Parst `dnf5 -C repoquery --available --qf "%{name}\\t%{summary}\\t%{evr}\\t%{reponame}\\n"`."""
    installed_pkgs = installed_pkgs or set()
    q_low = query.strip().lower()
    want_dev = any(w in q_low for w in ("devel", "debug", "doc", "lib"))
    items: list[dict] = []
    seen: set[str] = set()
    for line in text.splitlines():
        if "\t" not in line:
            continue
        f = line.split("\t")
        if len(f) < 2 or not f[0].strip():
            continue
        pkg = f[0].strip()
        if pkg in seen or not valid_pkg_name(pkg):
            continue
        if not want_dev and pkg.endswith(("-devel", "-debuginfo", "-debugsource", "-static", "-doc", "-docs")):
            continue
        seen.add(pkg)
        summary = f[1].strip() if len(f) > 1 else ""
        ver = f[2].strip() if len(f) > 2 else ""
        repo = f[3].strip() if len(f) > 3 else ""
        items.append({
            "id": pkg,
            "app_id": pkg,
            "name": pkg,
            "desc": summary,
            "version": ver,
            "source": "Fedora",
            "remote": repo,
            "installed": pkg in installed_pkgs,
        })
    items.sort(key=lambda it: (
        1 if ".plugin." in it["app_id"].lower() or "plugin" in it["name"].lower() else 0,
        0 if it["name"].lower() == q_low else (1 if it["name"].lower().startswith(q_low) else 2),
        len(it["name"]),
        it["name"].lower(),
    ))
    return items


def protected_hit(pkg: str) -> str | None:
    """Gibt den protected-Muster-Namen zurück, wenn das Paket kritisch ist.

    Treffer nur exakt oder mit Trenner (-, ., _) dahinter – kein bloßer
    Präfix-Treffer (z. B. ist „bash-completion“ kein Einzelfall von „bash“).
    """
    if not pkg:
        return None
    low = pkg.lower()
    for pat in PROTECTED_PACKAGES:
        p = pat.lower()
        if low == p or low.startswith(p + "-") or low.startswith(p + ".") \
                or low.startswith(p + "_"):
            return pat
    return None


def dir_size(path: Path) -> int:
    """Größe eines Ordners in Bytes (best effort, folgt keine Symlinks)."""
    total = 0
    try:
        for p in path.rglob("*"):
            try:
                if p.is_file() and not p.is_symlink():
                    total += p.stat().st_size
            except OSError:
                continue
    except OSError:
        pass  # Bewusster Fallback: optionale Quelle ohne Ergebnis – Suche/Scan läuft mit den übrigen Quellen weiter
    return total


def parse_desktop_file(path: Path) -> dict | None:
    """Liest eine .desktop-Datei; None bei NoDisplay oder defekten Dateien."""
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str  # Groß-/Kleinschreibung erhalten
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            content = "[Desktop Entry]\n" + f.read()
        cp.read_string(content)
    except (configparser.Error, OSError, ValueError, KeyError):
        return None
    if "Desktop Entry" not in cp:
        return None
    e = cp["Desktop Entry"]
    if e.get("Type", "Application") != "Application":
        return None
    try:
        if e.getboolean("NoDisplay", fallback=False):
            return None
    except ValueError:
        if e.get("NoDisplay", "").strip().lower() in ("true", "1", "yes"):
            return None
    name = e.get("Name", "").strip()
    if not name:
        return None
    exec_raw = e.get("Exec", "").strip()
    return {
        "name": name,
        "comment": e.get("Comment", "").strip(),
        "icon": e.get("Icon", "").strip(),
        "exec": exec_raw,
        "categories": e.get("Categories", ""),
        "path": str(path),
        "generic_name": e.get("GenericName", ""),
    }


def _exec_binary(exec_raw: str) -> str:
    """Erstes Argument aus Exec-Zeile bereinigen (%-Codes entfernen)."""
    if not exec_raw:
        return ""
    first = exec_raw.split()[0]
    first = re.sub(r"%[fFuUk]", "", first).strip('"')
    if first.startswith(("sh ", "env ", "setsid")):
        parts = exec_raw.split()
        first = parts[1] if len(parts) > 1 and parts[1].startswith("/") else first
    return first


class AppManagerService(QObject):
    scanDone = Signal("QVariant")   # {"apps": [...], "counts": {...}}
    scanFailed = Signal(str)
    scanningChanged = Signal(bool)
    searchDone = Signal("QVariant") # {"query": str, "items": [...]}
    searchingChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._apps: list[dict] = []
        self._pkg_sizes: dict[str, int] = {}
        self._pkg_sizes_ready = False
        self._scanning = False
        self._searching = False
        self._scan_gen = 0
        self._search_gen = 0
        self._lock = threading.Lock()

    scanning = Property(bool, lambda self: self._scanning, notify=scanningChanged)
    searching = Property(bool, lambda self: self._searching, notify=searchingChanged)

    @Slot(str)
    def search_store_async(self, query: str) -> None:
        q = (query or "").strip()
        if len(q) < 2:
            self.searchDone.emit({"query": q, "items": []})
            return
        from .util import AsyncTask
        self._searching = True
        self.searchingChanged.emit(True)
        self._search_gen += 1
        gen = self._search_gen
        task = AsyncTask(lambda: self.search_store(q))
        task.signals.done.connect(lambda res: self._on_search_done(res, gen))
        task.signals.error.connect(lambda msg: self._on_search_failed(msg, gen))
        self._search_task = task
        task.start()

    def _on_search_done(self, res, gen: int | None = None) -> None:
        if gen is not None and gen != self._search_gen:
            return  # ältere, langsamere Suche darf neuere Ergebnisse nicht überschreiben
        self._searching = False
        self.searchingChanged.emit(False)
        self.searchDone.emit(res)

    def _on_search_failed(self, _msg: str, gen: int | None = None) -> None:
        if gen is not None and gen != self._search_gen:
            return
        self._searching = False
        self.searchingChanged.emit(False)
        self.searchDone.emit({"query": "", "items": []})

    def search_store(self, query: str) -> dict:
        """Sucht passende Apps in Flathub/Flatpak und Fedora-Paketquellen."""
        q = re.sub(r"[^\w.+ -]", "", query.strip())
        if len(q) < 2:
            return {"query": query, "items": []}
        installed_fp = {a.get("app_id", "") for a in self._apps if a.get("source") == "Flatpak"}
        self._load_pkg_sizes()
        installed_rpm = set(self._pkg_sizes.keys())

        fp_items: list[dict] = []
        try:
            r = run(["flatpak", "search",
                     "--columns=application,name,description,version,remotes", q], timeout=25)
            if r.returncode == 0:
                fp_items = parse_flatpak_search(r.stdout, installed_fp)[:15]
        except Exception:  # noqa: BLE001
            pass  # Bewusster Fallback: optionale Quelle ohne Ergebnis – Suche/Scan läuft mit den übrigen Quellen weiter

        dnf_items: list[dict] = []
        try:
            pattern = f"*{q}*"
            r2 = run(["dnf5", "-C", "repoquery", "--available",
                      "--qf", "%{name}\t%{summary}\t%{evr}\t%{reponame}\n", pattern], timeout=25)
            if r2.returncode == 0:
                dnf_items = parse_dnf_search(r2.stdout, installed_rpm, query=q)[:15]
        except Exception:  # noqa: BLE001
            pass  # Bewusster Fallback: optionale Quelle ohne Ergebnis – Suche/Scan läuft mit den übrigen Quellen weiter

        # Dynamisch nach bestem Format für dieses Fedora-System bewerten & sortieren
        combined = recommend_store_items(fp_items + dnf_items, query=q)
        return {"query": query, "items": combined[:25]}

    # ------------------------------------------------------------- Scan ----
    @Slot()
    def scan_async(self) -> None:
        if self._scanning:
            return
        from .util import AsyncTask
        self._scanning = True
        self.scanningChanged.emit(True)
        self._scan_gen += 1
        gen = self._scan_gen
        task = AsyncTask(self.scan)
        task.signals.done.connect(lambda res: self._on_scan_done(res, gen))
        task.signals.error.connect(lambda msg: self._on_scan_failed(msg, gen))
        self._task = task
        task.start()

    def _on_scan_done(self, res, gen: int | None = None) -> None:
        if gen is not None and gen != self._scan_gen:
            return
        self._scanning = False
        self.scanningChanged.emit(False)
        self.scanDone.emit(res)

    def _on_scan_failed(self, msg: str, gen: int | None = None) -> None:
        if gen is not None and gen != self._scan_gen:
            return
        self._scanning = False
        self.scanningChanged.emit(False)
        self.scanFailed.emit(msg)

    def scan(self) -> dict:
        apps: list[dict] = []
        # Flatpaks (Benutzer + System)
        for scope in ("user", "system"):
            flag = f"--{scope}"
            try:
                r = run(["flatpak", "list", "--app", flag,
                         "--columns=application,name,version,size,origin"], timeout=60)
                for line in r.stdout.splitlines():
                    f = line.split("\t")
                    if len(f) >= 2 and f[0].strip():
                        size_txt = f[3].strip() if len(f) > 3 else ""
                        size_kb = None
                        # Formate wie "14,1 MB", "512,0 KiB", "1,2 GB"
                        m = re.match(r"^([\d.,]+)\s*(B|KiB|KB|MiB|MB|GiB|GB)?", size_txt)
                        if m:
                            val = float(m.group(1).replace(",", "."))
                            unit = m.group(2) or "KiB"
                            mult = {"B": 1, "KiB": 1024, "KB": 1024,
                                    "MiB": 1024**2, "MB": 1024**2,
                                    "GiB": 1024**3, "GB": 1024**3}[unit]
                            size_kb = int(val * mult / 1024)
                        apps.append({
                            "id": f"flatpak:{scope}:{f[0].strip()}",
                            "app_id": f[0].strip(),
                            "name": f[1].strip(),
                            "comment": "",
                            "version": f[2].strip() if len(f) > 2 else "",
                            "source": "Flatpak",
                            "scope": scope,
                            "icon": f[0].strip(),
                            "size_kb": size_kb,
                            "pkg": None,
                            "desktop": None,
                            "exec": f[0].strip(),
                            "data_paths": self._flatpak_data_paths(f[0].strip()),
                        })
            except Exception:  # noqa: BLE001
                continue
        # Desktop-Dateien: lokale (~/.local) überschreiben systemweite mit gleichem Dateinamen
        desktop_files: dict[str, Path] = {}
        for d in DESKTOP_DIRS:
            if not d.is_dir():
                continue
            for dp in sorted(d.glob("*.desktop")):
                desktop_files[dp.name] = dp
        for dname, dp in sorted(desktop_files.items()):
            info = parse_desktop_file(dp)
            if not info:
                continue
            is_local = str(dp).startswith(str(HOME))
            info.update({
                "id": dp.stem,
                "app_id": dp.stem,
                "source": "Lokal" if is_local else "Systempaket",
                "scope": "user" if is_local else "system",
                "version": "",
                "size_kb": None,
                "pkg": None,
                "desktop": str(dp),
                "data_paths": [],
            })
            apps.append(info)
        # RPM-Zuordnung + Größen (gecacht, ohne 200+ Subprozesse)
        self._load_pkg_sizes()
        rpm_ts = None
        try:
            import rpm
            rpm_ts = rpm.TransactionSet()
        except ImportError:
            rpm_ts = None
        for a in apps:
            if a["source"] in ("Systempaket", "Lokal") and a.get("desktop"):
                pkg = self._pkg_of_file(a["desktop"], rpm_ts=rpm_ts)
                if pkg:
                    a["pkg"] = pkg
                    a["size_kb"] = self._pkg_sizes.get(pkg)
            safety, safety_reason = classify_app_safety(a)
            a["safety"] = safety
            a["safety_reason"] = safety_reason
            # Systemkomponente = systemkritische Desktop-/Kernkomponente.
            # Diese blendet die Apps-Ansicht standardmäßig aus (Schalter vorhanden).
            cats = (a.get("categories") or a.get("Categories") or "")
            a["system_component"] = bool(
                safety == "critical"
                or (a.get("pkg") or "").lower().startswith(("plasma-", "kf6-"))
                or ("Settings" in cats and "Utility" not in cats and a["source"] == "Systempaket")
            )
        apps.sort(key=lambda a: a["name"].lower())
        self._apps = apps
        counts = {}
        for a in apps:
            counts[a["source"]] = counts.get(a["source"], 0) + 1
        return {"apps": apps, "counts": counts}

    def _load_pkg_sizes(self) -> None:
        # Scan- und Such-Worker können gleichzeitig hier landen → Lock.
        with self._lock:
            if self._pkg_sizes_ready:
                return
            self._pkg_sizes_ready = True
            try:
                r = run(["rpm", "-qa", "--qf", "%{NAME}\t%{SIZE}\n"], timeout=120)
                for line in r.stdout.splitlines():
                    f = line.split("\t")
                    if len(f) == 2:
                        try:
                            self._pkg_sizes[f[0]] = int(f[1]) // 1024
                        except ValueError:
                            pass  # Bewusster Fallback: optionale Quelle ohne Ergebnis – Suche/Scan läuft mit den übrigen Quellen weiter
            except Exception:  # noqa: BLE001
                pass  # Bewusster Fallback: optionale Quelle ohne Ergebnis – Suche/Scan läuft mit den übrigen Quellen weiter

    def _pkg_of_file(self, path: str, rpm_ts=None) -> str | None:
        if rpm_ts is not None:
            try:
                for hdr in rpm_ts.dbMatch("basenames", path):
                    name = hdr["name"]
                    if isinstance(name, bytes):
                        name = name.decode("utf-8", "replace")
                    if name:
                        return name
                return None
            except Exception:  # noqa: BLE001
                pass  # Bewusster Fallback: optionale Quelle ohne Ergebnis – Suche/Scan läuft mit den übrigen Quellen weiter
        try:
            r = run(["rpm", "-qf", "--qf", "%{NAME}\n", path], timeout=30)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip().splitlines()[0]
        except Exception:  # noqa: BLE001
            pass  # Bewusster Fallback: optionale Quelle ohne Ergebnis – Suche/Scan läuft mit den übrigen Quellen weiter
        return None

    def _flatpak_data_paths(self, app_id: str) -> list[dict]:
        base = HOME / ".var" / "app" / app_id
        out = []
        if base.is_dir():
            out.append({"path": str(base), "kind": "Flatpak-Daten"})
        return out

    # --------------------------------------------------- Deinstall-Vorschau --
    def uninstall_preview(self, app: dict) -> dict:
        """Sichere Vorab-Analyse OHNE Root: was würde entfernt, was bleibt übrig?"""
        result = {
            "app": app.get("name", ""),
            "blocked_by": [],
            "packages": [],
            "orphans_hint": 0,
            "data_paths": [],
            "data_size": 0,
            "flatpak_unused": False,
        }
        if app.get("source") == "Flatpak":
            app_id = app.get("app_id", "")
            for dp in self._flatpak_data_paths(app_id):
                p = Path(dp["path"])
                sz = dir_size(p)
                dp["size"] = sz
                result["data_paths"].append(dp)
                result["data_size"] += sz
            return result
        # System-/Lokal-App → Paket ermitteln
        pkg = app.get("pkg")
        if not pkg:
            if app.get("source") == "Systempaket":
                result["blocked_by"].append("Kein zugehöriges Systempaket gefunden")
            elif app.get("source") == "Lokal" and app.get("desktop"):
                dp = Path(app["desktop"])
                if dp.is_file():
                    result["data_paths"].append({
                        "path": str(dp),
                        "kind": "Desktop-Starter",
                        "size": dp.stat().st_size,
                    })
                    result["data_size"] += dp.stat().st_size
            return result
        # 1) Schutz-Check
        hit = protected_hit(pkg)
        if hit:
            result["blocked_by"].append(hit)
            return result
        # 2) Umgekehrt-Abhängigkeiten: Welche installierten Pakete brauchen DIESE App noch?
        try:
            rq = run(
                ["dnf5", "repoquery", "-C", "--installed", "--whatrequires", pkg, "--qf", "%{name}\n"],
                timeout=60,
            )
            if rq.returncode == 0:
                dependents = [
                    l.strip() for l in rq.stdout.splitlines()
                    if l.strip() and valid_pkg_name(l.strip()) and l.strip() != pkg
                ]
                if dependents:
                    result["blocked_by"].extend(dependents[:10])
                    return result
        except Exception:  # noqa: BLE001
            pass  # Bewusster Fallback: optionale Quelle ohne Ergebnis – Suche/Scan läuft mit den übrigen Quellen weiter
        # 3) Nutzer-Reste nur bei eindeutigem Namens-Match
        names = {pkg.lower(), app.get("app_id", "").lower(), app.get("id", "").lower()}
        for d in RESIDUE_DIRS:
            base = Path(d).expanduser()
            if not base.is_dir():
                continue
            for child in base.iterdir():
                cl = child.name.lower()
                if any(n and (cl == n or cl.startswith(n + ".") or cl.startswith(n + "-"))
                       for n in names) and child.name not in (".", ".."):
                    try:
                        if child.is_dir() or child.is_file():
                            sz = dir_size(child) if child.is_dir() else child.stat().st_size
                            result["data_paths"].append({"path": str(child), "kind": "Restdaten", "size": sz})
                            result["data_size"] += sz
                    except OSError:
                        continue
        return result

    def uninstall_preview_batch(self, apps: list[dict]) -> dict:
        """Analysiert mehrere ausgewählte Apps gesammelt für Batch-Deinstallation."""
        blocked: list[dict] = []
        removable: list[dict] = []
        all_data_paths: list[dict] = []
        seen_paths: set[str] = set()
        total_data_size = 0
        for app in apps:
            prev = self.uninstall_preview(app)
            if prev.get("blocked_by"):
                blocked.append({
                    "name": app.get("name", ""),
                    "reasons": prev["blocked_by"],
                })
            else:
                removable.append(app)
                for dp in prev.get("data_paths", []):
                    p = dp.get("path", "")
                    if p and p not in seen_paths:
                        seen_paths.add(p)
                        all_data_paths.append(dp)
                        total_data_size += int(dp.get("size", 0) or 0)
        return {
            "count": len(apps),
            "removable_count": len(removable),
            "removable_apps": removable,
            "blocked": blocked,
            "blocked_by": [f"{b['name']} ({', '.join(b['reasons'])})" for b in blocked],
            "data_paths": all_data_paths,
            "data_size": total_data_size,
        }

    def is_protected(self, pkg: str | None) -> bool:
        return bool(pkg and protected_hit(pkg))

    @property
    def apps(self) -> list[dict]:
        return self._apps