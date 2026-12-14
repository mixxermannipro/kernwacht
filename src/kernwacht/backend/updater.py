"""Intelligenter Update-Manager.

Quellen:
  1. DNF5-Systempakete (mit Klartext-Kategorien, JSON mit Text-Fallback)
  2. Flatpaks (Benutzer + System)
  3. Geräte-Firmware (fwupd/LVFS)
Lesende Prüfungen laufen ohne Root; Installation über pkexec-Helper.
Alle Kommandos laufen mit LC_ALL=C.UTF-8 (siehe util.run), damit deutsche
System-Locales niemals Parser brechen.
"""
from __future__ import annotations

import configparser
import json
import os
import re
import time
from pathlib import Path

from .util import (LAST_CHECK_FILE, Property, QObject, Signal, Slot,
                   append_update_log, run, save_json, translate_error,
                   valid_pkg_name, which)

HOME = Path.home()

# Zuordnung Paketname → Klartext-Kategorie (Reihenfolge = Priorität)
_CATEGORY_RULES: list[tuple[str, re.Pattern]] = [
    ("kernel", re.compile(
        r"^(kernel|kmod-|linux-firmware|mesa|xorg-x11-drv|nvidia|amd-gpu|"
        r"iwlwifi|sof-firmware|fwupd|fwupdate|microcode)", re.I)),
    ("desktop", re.compile(
        r"^(plasma|qt6|qt5|kwin|kde|sddm|kf6|frameworks|wayland|mutter|"
        r"gnome-shell|gtk|adwaita|papirus|qogir)", re.I)),
]

_SECURITY_FALLBACK = re.compile(
    r"(openssl|gnupg|glibc|sudo|polkit|shadow-utils|systemd|dbus|openssh|"
    r"cyrus-sasl|krb5|curl|libpng|xz-libs|libxml2|pam|kernel|firefox|chromium)", re.I)


def categorize_packages(names: list[str], security_names: set[str] | None = None) -> dict[str, list[str]]:
    """Ordnet Paketnamen Menschen-verständliche Gruppen zu."""
    security_names = security_names or set()
    groups: dict[str, list[str]] = {
        "security": [], "kernel": [], "desktop": [], "system": [],
    }
    for n in names:
        base = n
        if n in security_names:
            groups["security"].append(n)
            continue
        placed = False
        for cat, pat in _CATEGORY_RULES:
            if pat.search(base):
                groups[cat].append(n)
                placed = True
                break
        if not placed:
            if _SECURITY_FALLBACK.search(base):
                groups["security"].append(n)
            else:
                groups["system"].append(n)
    return groups


def parse_dnf5_check_upgrade(text: str) -> list[dict]:
    """Zerlegt die Text-Ausgabe von `dnf5 check-upgrade` in Paket-Einträge.

    Ignoriert deutsche/englische Kopfzeilen und Fortschritts-%-Zeilen."""
    items = []
    skip_exact = (
        "Paketquellen", "Aktualisierte", "Letzte", "Meta-Daten",
        "Fehler:", "Warnung:", "Zusammenfassung", "Last metadata",
        "Nothing to do", "Obsoleting", "Ersetzte", "Repositories",
    )
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("=", "-", "|")) or s.endswith(":"):
            continue
        if "|" in s or "%" in s:
            continue
        if any(s.startswith(m) for m in skip_exact):
            continue
        f = s.split()
        if len(f) >= 3 and f[1].isdigit() and f[2] == "-":
            continue
        if len(f) >= 2 and re.match(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$", f[0]) \
                and re.search(r"\d", f[1]):
            items.append({"name": f[0], "version": f[1], "raw": s})
    return items


def parse_dnf5_json(text: str) -> list[dict] | None:
    """Parst `dnf5 check-upgrade --json`.

    Unterstützt die bekannten Formen (Objekt mit upgrades-Liste,
    reine Liste, oder Map name→Info). Gibt None zurück, wenn das Format
    nicht erkannt wird – dann greift der getestete Text-Fallback.
    Leeres Objekt {} bedeutet „keine Updates“ (Rückgabe []).
    """
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    raw_items = None
    if isinstance(data, dict):
        if not data:
            return []
        for key in ("upgrades", "Upgrade", "packages", "Packages", "updates", "transactions"):
            val = data.get(key)
            if isinstance(val, list):
                raw_items = val
                break
        if raw_items is None:
            # Map-Form: {"firefox": {...}} oder {"firefox.x86_64": {...}}
            if all(isinstance(v, dict) for v in data.values()):
                raw_items = [{"name": k, **v} for k, v in data.items()]
            else:
                return None
    elif isinstance(data, list):
        raw_items = data
    else:
        return None

    items = []
    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or raw.get("Name") or "").strip()
        if not name:
            continue
        arch = str(raw.get("arch") or raw.get("Arch") or "").strip()
        known_arches = ("x86_64", "noarch", "i686", "aarch64", "src", "ppc64le", "s390x")
        if arch and not any(name.endswith("." + a) for a in known_arches):
            full = f"{name}.{arch}"
        else:
            full = name
        version = str(raw.get("evr") or raw.get("EVR") or "").strip()
        if not version:
            ver = str(raw.get("version") or raw.get("Version") or "").strip()
            rel = str(raw.get("release") or raw.get("Release") or "").strip()
            epoch = str(raw.get("epoch") or raw.get("Epoch") or "").strip()
            version = ((epoch + ":") if epoch and epoch != "0" else "") + ver
            if rel:
                version += "-" + rel
        size = raw.get("size") or raw.get("download_size") or raw.get("downloadsize")
        item = {"name": full, "version": version}
        try:
            if size is not None:
                item["size"] = int(size)
        except (TypeError, ValueError):
            pass  # Bewusster Fallback: optionale Zusatzdaten (Sicherheit/Größe/Version) – Einträge bleiben ohne sie gültig
        repo = str(raw.get("repo") or raw.get("repository") or "").strip()
        if repo:
            item["repo"] = repo
        items.append(item)
    if raw_items and not items:
        return None  # Format erkannt, aber nichts Brauchbares → Text-Fallback
    return items


def parse_flatpak_list(text: str) -> list[dict]:
    """`flatpak ... --columns=application,name,version,[size,]origin` → dicts (Tab-getrennt)."""
    items = []
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) >= 2 and f[0].strip():
            if len(f) == 4:
                size = ""
                origin = f[3].strip()
            else:
                size = f[3].strip() if len(f) > 3 else ""
                origin = f[4].strip() if len(f) > 4 else ""
            items.append({
                "name": f[1].strip() or f[0].strip(),
                "app_id": f[0].strip(),
                "version": f[2].strip() if len(f) > 2 else "",
                "size": size,
                "origin": origin,
            })
    return items


def parse_fwupd_json(text: str) -> list[dict]:
    """Parst `fwupdmgr get-updates --json` in eine Liste verfügbarer Firmware-Updates."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    out = []
    for dev in data.get("Devices", []) or []:
        releases = dev.get("Releases") or []
        if not releases:
            continue
        rel = releases[0] or {}
        rel_ver = str(rel.get("Version") or "").strip()
        if not rel_ver:
            continue
        out.append({
            "name": str(dev.get("Name") or dev.get("Summary") or "Geräte-Firmware").strip(),
            "current": str(dev.get("Version") or "").strip(),
            "release": rel_ver,
            "id": str(dev.get("Id") or dev.get("ID") or dev.get("Guid") or "").strip(),
        })
    return out


def kernel_reboot_needed(running_release: str, installed_releases: list[str]) -> bool:
    """Neustart nötig, wenn ein neuerer Kernel installiert ist als der laufende.

    Vergleicht die Versionsnummern im Release-Namen (z. B. 6.18.9-…). Reine
    Funktion für Tests – kein Plugin nötig, keine Fehlalarme durch Fehlercodes.
    """
    def key(rel: str):
        m = re.match(r"(\d+)\.(\d+)\.(\d+)", rel or "")
        return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)
    if not running_release or not installed_releases:
        return False
    return any(key(rel) > key(running_release) for rel in installed_releases)


_DESKTOP_EXEC_CACHE: dict[str, dict] | None = None


def desktop_exec_map() -> dict[str, dict]:
    """Paketname (Exec-Basis) → {name, icon, desktop} aus .desktop-Dateien (gecacht)."""
    global _DESKTOP_EXEC_CACHE
    if _DESKTOP_EXEC_CACHE is not None:
        return _DESKTOP_EXEC_CACHE
    cache: dict[str, dict] = {}
    dirs = [Path("/usr/share/applications"),
            Path("~/.local/share/applications").expanduser(),
            Path("/var/lib/flatpak/exports/share/applications"),
            Path("~/.local/share/flatpak/exports/share/applications").expanduser()]
    for d in dirs:
        if not d.is_dir():
            continue
        for dp in sorted(d.glob("*.desktop")):
            try:
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                cp.optionxform = str
                with open(dp, encoding="utf-8", errors="replace") as f:
                    cp.read_string("[Desktop Entry]\n" + f.read())
                e = cp["Desktop Entry"]
                if e.getboolean("NoDisplay", fallback=False):
                    continue
                exec_raw = e.get("Exec", "").strip()
                name = e.get("Name", "").strip()
                if not exec_raw or not name:
                    continue
                tokens = [t for t in exec_raw.split() if not t.startswith("%")]
                if tokens and tokens[0] in ("env", "nice", "ionice", "setsid"):
                    tokens = tokens[1:]
                    while tokens and "=" in tokens[0] and not tokens[0].startswith("/"):
                        tokens = tokens[1:]
                if not tokens:
                    continue
                base = tokens[0].rsplit("/", 1)[-1]
                if base and base not in cache:
                    cache[base] = {"name": name, "icon": e.get("Icon", "").strip() or dp.stem,
                                   "desktop": str(dp)}
            except (configparser.Error, OSError, KeyError, ValueError):
                continue
    _DESKTOP_EXEC_CACHE = cache
    return cache


class UpdaterService(QObject):
    checkDone = Signal("QVariant")     # {"sources": [...], "total": n, "reboot": bool, "errors": [...]}
    checkProgress = Signal(str)    # Statuszeile für UI
    checkFailed = Signal(str)
    checkingChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_result: dict | None = None
        self._checking = False
        self._task = None
        self._check_gen = 0

    def _get_checking(self) -> bool:
        return self._checking

    def _get_last_result(self):
        return self._last_result

    checking = Property(bool, _get_checking, notify=checkingChanged)
    lastResult = Property("QVariant", _get_last_result, notify=checkDone)

    # ------------------------------------------------------------- Prüfen --
    @Slot(bool)
    def check_async(self, force: bool = False) -> None:
        if self._checking:
            return  # Doppelklick-Schutz: keine parallele Prüfung
        from .util import AsyncTask
        self._checking = True
        self.checkingChanged.emit(True)
        self._check_gen += 1
        gen = self._check_gen
        task = AsyncTask(lambda: self._check_all(force))
        task.signals.done.connect(lambda res: self._on_checked(res, gen))
        task.signals.error.connect(lambda msg: self._on_check_failed(msg, gen))
        self._task = task  # Referenz halten
        task.start()

    def _on_checked(self, result, gen: int | None = None) -> None:
        if gen is not None and gen != self._check_gen:
            return  # veraltetes Ergebnis verwerfen
        self._checking = False
        self.checkingChanged.emit(False)
        self._last_result = result
        self.checkDone.emit(result)

    def _on_check_failed(self, msg: str, gen: int | None = None) -> None:
        if gen is not None and gen != self._check_gen:
            return
        self._checking = False
        self.checkingChanged.emit(False)
        self.checkFailed.emit(translate_error(msg))

    def _check_all(self, force: bool) -> dict:
        errors: list[str] = []
        self.checkProgress.emit("Prüfe Apps und System …")
        dnf_items, dnf_failed = self._check_dnf(refresh=force)
        if dnf_failed:
            errors.append(translate_error("dnf5 check-upgrade fehlgeschlagen", 1))
        self.checkProgress.emit("Prüfe Apps …")
        flatpak_items, fp_failed = self._check_flatpak()
        if fp_failed:
            errors.append(translate_error("flatpak remote-ls fehlgeschlagen", 1))
        self.checkProgress.emit("Prüfe Geräte-Firmware …")
        fw_items = self._check_firmware()

        if dnf_failed and fp_failed:
            raise RuntimeError("Prüfung fehlgeschlagen – keine Quelle konnte gelesen werden.")

        self._enrich_dnf_items(dnf_items)
        self._enrich_flatpak_items(flatpak_items)

        total = len(dnf_items) + len(flatpak_items) + len(fw_items)
        result = {
            "ts": int(time.time()),
            "total": total,
            "dnf": dnf_items,
            "flatpak": flatpak_items,
            "firmware": fw_items,
            "reboot": self.needs_reboot(),
            "errors": errors,
        }
        save_json(LAST_CHECK_FILE, {"ts": result["ts"], "total": total})
        return result

    def _enrich_dnf_items(self, items: list[dict]) -> None:
        """Ergänzt Desktop-Apps unter den DNF-Paketen um Klarnamen, Icon und Ist-Version."""
        if not items:
            return
        exec_map = desktop_exec_map()
        app_pkgs: list[str] = []
        for it in items:
            base = it["name"].rsplit(".", 1)[0] if "." in it["name"] else it["name"]
            # Paketnamen mit Architektur-Suffix („firefox.x86_64“) und ohne
            info = exec_map.get(base) or exec_map.get(it["name"])
            if info:
                it["is_app"] = True
                it["app_name"] = info["name"]
                it["icon"] = info["icon"]
                app_pkgs.append(base)
        if app_pkgs:
            try:
                r = run(["rpm", "-q", "--qf", "%{NAME}\t%{VERSION}\n", *app_pkgs], timeout=60)
                if r.returncode == 0:
                    current = {}
                    for line in r.stdout.splitlines():
                        f = line.split("\t")
                        if len(f) == 2:
                            current[f[0].strip()] = f[1].strip()
                    for it in items:
                        if it.get("is_app"):
                            base = it["name"].rsplit(".", 1)[0] if "." in it["name"] else it["name"]
                            if base in current:
                                it["current"] = current[base]
            except Exception:  # noqa: BLE001
                pass  # Bewusster Fallback: optionale Zusatzdaten (Sicherheit/Größe/Version) – Einträge bleiben ohne sie gültig

    def _enrich_flatpak_items(self, items: list[dict]) -> None:
        """Ergänzt die aktuell installierte Flatpak-Version für den Versionssprung."""
        if not items:
            return
        current: dict[str, str] = {}
        for flag in ("--user", "--system"):
            try:
                r = run(["flatpak", "list", "--app", flag,
                         "--columns=application,version"], timeout=60)
                if r.returncode == 0:
                    for line in r.stdout.splitlines():
                        f = line.split("\t")
                        if len(f) >= 2 and f[0].strip():
                            current[f[0].strip()] = f[1].strip()
            except Exception:  # noqa: BLE001
                continue
        for it in items:
            if it.get("app_id") in current:
                it["current"] = current[it["app_id"]]

    def _check_dnf(self, refresh: bool = True) -> tuple[list[dict], bool]:
        if not which("dnf5"):
            return [], True
        args = ["dnf5", "check-upgrade"] + (["--refresh"] if refresh else ["-C"])
        try:
            rj = run(args + ["--json"], timeout=300)
        except Exception:  # noqa: BLE001
            return [], True
        # dnf5 gibt 100 zurück, wenn Updates verfügbar sind – das ist kein Fehler.
        if rj.returncode not in (0, 100):
            return [], True
        items = parse_dnf5_json(rj.stdout)
        if items is None:
            # Format nicht erkannt → getesteter Text-Fallback (gleiche Daten, ohne --json)
            try:
                rt = run(args, timeout=300)
            except Exception:  # noqa: BLE001
                return [], True
            if rt.returncode not in (0, 100):
                return [], True
            items = parse_dnf5_check_upgrade(rt.stdout)
        # Sicherheits-Updates + Größen: nur verfügbare Upgrades prüfen (gecachte Metadaten)
        try:
            rq = run(
                ["dnf5", "repoquery", "-C", "--upgrades", "--security",
                 "--qf", "%{name}.%{arch}\n"], timeout=120)
            if rq.returncode == 0:
                sec = {l.strip() for l in rq.stdout.splitlines()
                       if l.strip() and valid_pkg_name(l.strip())}
                sec_base = {s.rsplit(".", 1)[0] for s in sec}
                for it in items:
                    base = it["name"].rsplit(".", 1)[0]
                    if it["name"] in sec or base in sec_base:
                        it["security"] = True
        except Exception:  # noqa: BLE001
            pass  # Bewusster Fallback: optionale Zusatzdaten (Sicherheit/Größe/Version) – Einträge bleiben ohne sie gültig
        try:
            rq2 = run(
                ["dnf5", "repoquery", "-C", "--upgrades",
                 "--qf", "%{name}.%{arch}\t%{size}\n"], timeout=120)
            if rq2.returncode == 0:
                sizes = {}
                for line in rq2.stdout.splitlines():
                    f = line.split("\t")
                    if len(f) == 2 and f[0].strip():
                        try:
                            sizes[f[0].strip()] = int(f[1])
                        except ValueError:
                            pass  # Bewusster Fallback: optionale Zusatzdaten (Sicherheit/Größe/Version) – Einträge bleiben ohne sie gültig
                for it in items:
                    if it["name"] in sizes:
                        it["size"] = sizes[it["name"]]
                    else:
                        base = it["name"].rsplit(".", 1)[0]
                        for key, val in sizes.items():
                            if key.rsplit(".", 1)[0] == base:
                                it["size"] = val
                                break
        except Exception:  # noqa: BLE001
            pass  # Bewusster Fallback: optionale Zusatzdaten (Sicherheit/Größe/Version) – Einträge bleiben ohne sie gültig
        return items, False

    def _check_flatpak(self) -> tuple[list[dict], bool]:
        if not which("flatpak"):
            return [], True
        items = []
        failed = 0
        for scope, flag in (("user", "--user"), ("system", "--system")):
            try:
                r = run(["flatpak", "remote-ls", "--updates", "--app", flag,
                         "--columns=application,name,version,origin"], timeout=180)
                if r.returncode != 0:
                    failed += 1
                    continue
                for it in parse_flatpak_list(r.stdout):
                    it["scope"] = scope
                    items.append(it)
            except Exception:  # noqa: BLE001
                failed += 1
                continue
        return items, failed == 2

    def _check_firmware(self) -> list[dict]:
        if not which("fwupdmgr"):
            return []
        try:
            run(["fwupdmgr", "refresh"], timeout=120)  # darf ohne Root scheitern – egal
            rj = run(["fwupdmgr", "get-updates", "--json"], timeout=180)
            if rj.stdout.strip().startswith("{"):
                return parse_fwupd_json(rj.stdout)
            r = run(["fwupdmgr", "get-updates"], timeout=180)
        except Exception:  # noqa: BLE001
            return []
        # RC 2/1 ohne Treffer = aktuell; RC 0 = Updates verfügbar (Ausgabe parsen)
        if r.returncode in (1, 2) and "Updates" not in r.stdout and "Aktualisier" not in r.stdout:
            return []
        devices = []
        current_dev = None
        for line in r.stdout.splitlines():
            m2 = re.match(r"^(\S.*?):\s*$", line.strip())
            if m2 and "version" not in line.lower():
                current_dev = {"name": m2.group(1).strip(), "current": "", "release": "", "id": ""}
                devices.append(current_dev)
            m3 = re.search(
                r"(Current version|Aktuelle Version|Release|New version|Empfohlene Version)\s*:\s*(\S+)",
                line,
            )
            if m3 and current_dev:
                if m3.group(1) in ("Current version", "Aktuelle Version"):
                    current_dev["current"] = m3.group(2)
                else:
                    current_dev["release"] = m3.group(2)
        return [d for d in devices if d["release"]] if devices else (
            [{"name": "Geräte-Firmware", "current": "", "release": "verfügbar", "id": ""}]
            if r.returncode == 0 and r.stdout.strip() else [])

    # ------------------------------------------------------- Installieren --
    @Slot("QVariantMap", "QVariantMap", result="QVariantMap")
    def install_plan(self, result, selected) -> dict:
        """Baut aus Check-Ergebnis + Auswahl, was installiert werden soll.

        selected: {"dnf": bool|list[str] (Paketnamen mit Architektur),
                   "flatpak_user": bool|list[str] (App-IDs),
                   "flatpak_system": bool|list[str] (App-IDs),
                   "firmware": bool|list[str] (Geräte-IDs oder "all")}
        Erzeugt je App/Firmware-Eintrag einen eigenen Schritt, damit exakt
        die Auswahl installiert wird (kein „alles aktualisieren“).
        """
        from .util import to_py
        result = to_py(result) if isinstance(result, dict) else {}
        selected = to_py(selected) if isinstance(selected, dict) else {}
        plan = []
        dnf_sel = selected.get("dnf")
        if dnf_sel:
            pkgs = dnf_sel if isinstance(dnf_sel, list) else \
                [i["name"] for i in result.get("dnf", [])]
            pkgs = [str(p) for p in pkgs if valid_pkg_name(str(p))]
            if pkgs:
                plan.append(("dnf", pkgs))
        for scope_key, kind in (("flatpak_user", "flatpak_user_one"),
                                ("flatpak_system", "flatpak_system_one")):
            sel = selected.get(scope_key)
            if not sel:
                continue
            if sel is True:
                for it in result.get("flatpak", []):
                    want_scope = "user" if scope_key == "flatpak_user" else "system"
                    if it.get("scope") == want_scope and it.get("app_id"):
                        plan.append((kind, {"id": str(it["app_id"]), "scope": want_scope}))
            elif isinstance(sel, list):
                want_scope = "user" if scope_key == "flatpak_user" else "system"
                for app_id in sel:
                    if app_id:
                        plan.append((kind, {"id": str(app_id), "scope": want_scope}))
        fw_sel = selected.get("firmware")
        if fw_sel:
            if fw_sel is True:
                fw_items = result.get("firmware", []) or []
                ids = [str(i.get("id")) for i in fw_items if i.get("id")]
                if ids and len(ids) == len(fw_items):
                    for fid in ids:
                        plan.append(("firmware_one", {"id": fid}))
                elif fw_items:
                    plan.append(("firmware", None))
            elif isinstance(fw_sel, list):
                known = {str(i.get("id")): i for i in (result.get("firmware") or []) if i.get("id")}
                picked = [str(x) for x in fw_sel if str(x) in known]
                if picked and len(picked) == len(fw_sel):
                    for fid in picked:
                        plan.append(("firmware_one", {"id": fid}))
                elif fw_sel:
                    plan.append(("firmware", None))
        return {"steps": plan}

    def needs_reboot(self) -> bool:
        """Vergleicht laufenden Kernel mit installierten Kernel-Paketen (kein Plugin nötig)."""
        if not which("rpm"):
            return False
        try:
            r = run(["rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}\n", "kernel-core"], timeout=30)
            if r.returncode != 0:
                return False
            installed = [l.strip() for l in r.stdout.splitlines() if l.strip()]
            # %{VERSION}-%{RELEASE} ergibt z. B. 6.18.9-200.fc45 – laufender Vergleich über Tupel
            running = os.uname().release
            # Installierte Releases auf das uname-Format (6.18.9-200.fc45) bringen:
            return kernel_reboot_needed(running, installed)
        except Exception:  # noqa: BLE001
            return False

    def log_update(self, source: str, count: int) -> None:
        append_update_log({"source": source, "count": count})
