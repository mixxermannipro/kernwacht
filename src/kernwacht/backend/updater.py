"""Intelligenter Update-Manager.

Quellen:
  1. DNF5-Systempakete (mit Klartext-Kategorien, JSON mit Text-Fallback)
  2. Flatpaks: Benutzer- und System-Apps sowie Laufzeiten (Runtimes)
  3. Geräte-Firmware (fwupd/LVFS)
  4. Benutzerwerkzeuge: npm global, Cargo-Installationen, rustup-Toolchains
  5. AppImages werden gefunden und als manuell zu prüfende Programme erklärt
Lesende Prüfungen laufen ohne Root; Systemänderungen über pkexec-Helper.
Alle Kommandos laufen mit LC_ALL=C.UTF-8 (siehe util.run), damit deutsche
System-Locales niemals Parser brechen.
"""
from __future__ import annotations

import configparser
import json
import os
import re
import shlex
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .util import (LAST_CHECK_FILE, Property, QObject, Signal, Slot,
                   append_update_log, run, save_json, tool_binary,
                   translate_error, valid_cargo_crate, valid_flatpak_ref,
                   valid_npm_package, valid_pkg_name, valid_rustup_target,
                   which)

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


def parse_flatpak_runtime_list(text: str) -> list[dict]:
    """`flatpak remote-ls --runtime ... --columns=ref,application,name,version,origin`."""
    items = []
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) < 2:
            continue
        ref = f[0].strip()
        if not ref or "/" not in ref or not valid_flatpak_ref(ref):
            continue
        app_id = f[1].strip() or ref.split("/", 1)[0]
        items.append({
            "ref": ref,
            "app_id": app_id,
            "name": f[2].strip() if len(f) > 2 and f[2].strip() else app_id,
            "version": f[3].strip() if len(f) > 3 else "",
            "origin": f[4].strip() if len(f) > 4 else "",
        })
    return items


def parse_npm_outdated(text: str) -> list[dict]:
    """Parst `npm outdated -g --json` (Map Paketname → Zustand)."""
    try:
        data = json.loads(text or "")
    except (ValueError, TypeError):
        return []
    if not isinstance(data, dict):
        return []
    items = []
    for pkg, info in data.items():
        if not isinstance(pkg, str) or not valid_npm_package(pkg) or not isinstance(info, dict):
            continue
        current = str(info.get("current") or "").strip()
        latest = str(info.get("latest") or info.get("wanted") or "").strip()
        if not latest:
            continue
        items.append({
            "name": pkg,
            "package": pkg,
            "current": current,
            "version": latest,
            "wanted": str(info.get("wanted") or "").strip(),
            "source": "npm",
            "kind": "tool",
            "icon": "package-x-generic",
            "location": str(info.get("location") or "").strip(),
            "id": f"npm:{pkg}",
        })
    items.sort(key=lambda it: it["name"].lower())
    return items


def parse_cargo_install_list(text: str) -> list[dict]:
    """Parst `cargo install --list`: 'name v1.2.3:' plus optionale Binärzeilen."""
    items = []
    for line in (text or "").splitlines():
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9_-]*)\s+v([0-9][0-9A-Za-z.+-]*)(?:\s+\([^)]*\))?:\s*$", line.strip())
        if not m:
            continue
        name, version = m.group(1), m.group(2)
        if not valid_cargo_crate(name):
            continue
        items.append({
            "name": name,
            "current": version,
            "source": "cargo",
            "kind": "tool",
            "icon": "text-x-rust",
            "id": f"cargo:{name}",
        })
    return items


def parse_rustup_check(text: str) -> list[dict]:
    """Parst `rustup check`; nur Zeilen mit verfügbarem Update werden Einträge."""
    items = []
    for line in (text or "").splitlines():
        s = line.strip()
        if " - " not in s:
            continue
        name, rest = s.split(" - ", 1)
        name = name.strip()
        if not valid_rustup_target(name):
            continue
        if "update available" not in rest.lower():
            continue
        m = re.search(r"update available:?\s*(\S+)(?:\s*\([^)]*\))?\s*->\s*(\S+)",
                      rest, re.I)
        if not m:
            continue
        items.append({
            "name": name,
            "current": m.group(1).strip(),
            "version": m.group(2).strip(),
            "source": "rustup",
            "kind": "tool",
            "icon": "text-x-rust",
            "id": f"rustup:{name}",
        })
    return items


def _appimage_display_name(filename: str) -> str:
    raw = filename[:-9] if filename.lower().endswith(".appimage") else filename
    raw = re.sub(r"[-_](?:x86_64|amd64|aarch64|arm64)$", "", raw, flags=re.I)
    pretty = raw.replace("_", " ").replace("-", " ").strip()
    if pretty and pretty == pretty.lower():
        pretty = " ".join(part[:1].upper() + part[1:] for part in pretty.split())
    return pretty or raw or filename


def find_appimages(roots: list[Path] | None = None, max_depth: int = 3) -> list[dict]:
    """Findet AppImage-Dateien in üblichen Benutzerordnern (ohne Systemsuche)."""
    search_roots = roots if roots is not None else [
        HOME / "Applications", HOME / ".local/bin", HOME / "Programme",
        HOME / "AppImages", HOME / "bin",
    ]
    items = []
    seen: set[str] = set()
    for root in search_roots:
        root = Path(root)
        if not root.is_dir():
            continue
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            folder, depth = stack.pop()
            try:
                entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_dir():
                        if depth < max_depth and not entry.is_symlink() \
                                and entry.name not in (".git", "node_modules"):
                            stack.append((entry, depth + 1))
                        continue
                    if not entry.is_file() or not entry.name.lower().endswith(".appimage"):
                        continue
                    path = str(entry)
                    if path in seen:
                        continue
                    seen.add(path)
                    zsync = entry.with_name(entry.name + ".zsync").is_file()
                    items.append({
                        "id": "appimage:" + path,
                        "name": _appimage_display_name(entry.name),
                        "path": path,
                        "source": "AppImage",
                        "kind": "manual",
                        "icon": "application-x-executable",
                        "has_zsync": zsync,
                        "manual": True,
                        "hint": "AppImage-Programme aktualisieren sich meist selbst: "
                                "Öffne die App und suche dort nach „Nach Updates suchen“ "
                                "oder lade die neue Version auf der Hersteller-Website.",
                    })
                except OSError:
                    continue
    items.sort(key=lambda it: it["name"].lower())
    return items


_APPIMAGE_HINT = ("AppImage-Programme aktualisieren sich meist selbst: "
                  "Öffne die App und suche dort nach „Nach Updates suchen“ "
                  "oder lade die neue Version auf der Hersteller-Website.")


def desktop_appimage_info(dirs: list[Path] | None = None) -> dict[str, dict]:
    """AppImage-Pfad → Name/Icon/Desktop-Datei aus installierten .desktop-Startern."""
    folders = dirs if dirs is not None else [
        Path.home() / ".local/share/applications",
        Path("/usr/share/applications"),
    ]
    info: dict[str, dict] = {}
    for d in folders:
        if not Path(d).is_dir():
            continue
        for dp in sorted(Path(d).glob("*.desktop")):
            try:
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                cp.optionxform = str
                with open(dp, encoding="utf-8", errors="replace") as f:
                    cp.read_string("[Desktop Entry]\n" + f.read())
                e = cp["Desktop Entry"]
                if e.getboolean("NoDisplay", fallback=False):
                    continue
                try:
                    tokens = shlex.split(e.get("Exec", ""))
                except ValueError:
                    continue
                for token in tokens:
                    if not token.lower().endswith(".appimage"):
                        continue
                    p = Path(token).expanduser()
                    if not p.is_absolute() or not p.is_file():
                        continue
                    key = os.path.normpath(str(p))
                    if key not in info:
                        info[key] = {
                            "name": e.get("Name", "").strip() or _appimage_display_name(p.name),
                            "icon": e.get("Icon", "").strip() or "application-x-executable",
                            "desktop": str(dp),
                        }
            except (configparser.Error, OSError, KeyError, ValueError):
                continue
    return info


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
        skipped: list[str] = []
        self.checkProgress.emit("Prüfe Apps und System …")
        dnf_items, dnf_failed = self._check_dnf(refresh=force)
        if dnf_failed:
            errors.append("Die Fedora-Systempakete konnten nicht geprüft werden. "
                          "Bitte prüfe deine Internetverbindung und versuche es erneut.")
        self.checkProgress.emit("Prüfe Flatpak-Apps und Laufzeiten …")
        flatpak_items, fp_failed = self._check_flatpak()
        if fp_failed:
            errors.append("Die Flatpak-Apps konnten nicht geprüft werden.")
        runtime_items, rt_failed = self._check_flatpak_runtimes()
        if rt_failed:
            errors.append("Die Flatpak-Laufzeiten konnten nicht geprüft werden.")
        self.checkProgress.emit("Prüfe Geräte-Firmware …")
        fw_items = self._check_firmware()
        self.checkProgress.emit("Prüfe Werkzeuge (npm, Cargo, rustup) …")
        tool_items, tool_skipped, tool_errors = self._check_tools()
        skipped.extend(tool_skipped)
        errors.extend(tool_errors)
        self.checkProgress.emit("Suche AppImages …")
        appimages = self._check_appimages()

        if dnf_failed and fp_failed and rt_failed and not tool_items:
            raise RuntimeError("Prüfung fehlgeschlagen – keine Quelle konnte gelesen werden.")

        self._enrich_dnf_items(dnf_items)
        self._enrich_flatpak_items(flatpak_items)
        self._enrich_flatpak_runtime_items(runtime_items)

        total = (len(dnf_items) + len(flatpak_items) + len(runtime_items)
                 + len(tool_items) + len(fw_items))
        result = {
            "ts": int(time.time()),
            "total": total,
            "dnf": dnf_items,
            "flatpak": flatpak_items,
            "flatpak_runtimes": runtime_items,
            "tools": tool_items,
            "firmware": fw_items,
            "appimages": appimages,
            "skipped": skipped,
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

    def _enrich_flatpak_runtime_items(self, items: list[dict]) -> None:
        """Ergänzt die aktuell installierte Version einer Flatpak-Laufzeit."""
        if not items:
            return
        current: dict[tuple[str, str], str] = {}
        for scope, flag in (("user", "--user"), ("system", "--system")):
            try:
                r = run(["flatpak", "list", "--runtime", flag,
                         "--columns=ref,version"], timeout=60)
                if r.returncode == 0:
                    for line in r.stdout.splitlines():
                        f = line.split("\t")
                        if len(f) >= 2 and f[0].strip():
                            current[(scope, f[0].strip())] = f[1].strip()
            except Exception:  # noqa: BLE001
                continue
        for it in items:
            cur = current.get((it.get("scope", ""), it.get("ref", "")))
            if cur:
                it["current"] = cur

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
                    it["kind"] = "app"
                    it["id"] = f"flatpak:{scope}:{it['app_id']}"
                    items.append(it)
            except Exception:  # noqa: BLE001
                failed += 1
                continue
        return items, failed == 2

    def _check_flatpak_runtimes(self) -> tuple[list[dict], bool]:
        """Prüft Flatpak-Laufzeiten (Runtimes) getrennt je Benutzer/System."""
        if not which("flatpak"):
            return [], True
        items = []
        failed = 0
        for scope, flag in (("user", "--user"), ("system", "--system")):
            try:
                r = run(["flatpak", "remote-ls", "--updates", "--runtime", flag,
                         "--columns=ref,application,name,version,origin"], timeout=180)
                if r.returncode != 0:
                    failed += 1
                    continue
                for it in parse_flatpak_runtime_list(r.stdout):
                    it["scope"] = scope
                    it["kind"] = "runtime"
                    it["id"] = f"flatpak-runtime:{scope}:{it['ref']}"
                    items.append(it)
            except Exception:  # noqa: BLE001
                failed += 1
                continue
        return items, failed == 2

    def _check_tools(self) -> tuple[list[dict], list[str], list[str]]:
        """Prüft npm, Cargo und rustup im Benutzerordner (ohne Root)."""
        items: list[dict] = []
        skipped: list[str] = []
        errors: list[str] = []

        npm_bin = tool_binary("npm")
        if not npm_bin:
            skipped.append("npm (Node.js-Werkzeuge)")
        else:
            try:
                r = run([npm_bin, "outdated", "-g", "--json"], timeout=90)
                if r.returncode in (0, 1):
                    items.extend(parse_npm_outdated(r.stdout))
                else:
                    errors.append("Die globalen npm-Werkzeuge konnten nicht geprüft werden.")
            except Exception:  # noqa: BLE001
                errors.append("Die globalen npm-Werkzeuge konnten nicht geprüft werden.")

        cargo_bin = tool_binary("cargo")
        if not cargo_bin:
            skipped.append("Cargo")
        else:
            try:
                r = run([cargo_bin, "install", "--list"], timeout=60)
                if r.returncode != 0:
                    errors.append("Die mit Cargo installierten Werkzeuge konnten nicht gelesen werden.")
                else:
                    installed = parse_cargo_install_list(r.stdout)
                    failed_lookups = 0
                    candidates = installed[:25]
                    if len(candidates) > 1:
                        with ThreadPoolExecutor(max_workers=min(6, len(candidates))) as pool:
                            versions = list(pool.map(
                                lambda it: self._crate_latest_version(it["name"]), candidates))
                    else:
                        versions = [self._crate_latest_version(it["name"]) for it in candidates]
                    for it, latest in zip(candidates, versions):
                        if not latest:
                            failed_lookups += 1
                            continue
                        if latest == it.get("current"):
                            continue
                        entry = dict(it)
                        entry["version"] = latest
                        items.append(entry)
                    if failed_lookups and not items:
                        errors.append("Die Cargo-Versionen konnten nicht mit crates.io abgeglichen werden.")
            except Exception:  # noqa: BLE001
                errors.append("Die mit Cargo installierten Werkzeuge konnten nicht geprüft werden.")

        rustup_bin = tool_binary("rustup")
        if not rustup_bin:
            skipped.append("rustup")
        else:
            try:
                r = run([rustup_bin, "check"], timeout=90)
                if r.returncode in (0, 100):
                    items.extend(parse_rustup_check(r.stdout))
                else:
                    errors.append("Die Rust-Toolchains konnten nicht geprüft werden.")
            except Exception:  # noqa: BLE001
                errors.append("Die Rust-Toolchains konnten nicht geprüft werden.")

        items.sort(key=lambda it: (it.get("source", ""), it.get("name", "").lower()))
        return items, skipped, errors

    def _crate_latest_version(self, name: str) -> str:
        if not valid_cargo_crate(name):
            return ""
        try:
            req = urllib.request.Request(
                f"https://crates.io/api/v1/crates/{name}",
                headers={"User-Agent": "Kernwacht/2.1 (update check)"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.load(resp)
            crate = data.get("crate", {}) if isinstance(data, dict) else {}
            return str(crate.get("max_stable_version") or crate.get("max_version") or "").strip()
        except (urllib.error.URLError, ValueError, OSError, TimeoutError):
            return ""

    def _check_appimages(self) -> list[dict]:
        """Findet AppImages in üblichen Ordnern und zusätzlich aus Desktop-Startern."""
        desktop_info = desktop_appimage_info()
        items = find_appimages()
        seen: set[str] = set()
        for it in items:
            key = os.path.normpath(it["path"])
            it["id"] = "appimage:" + it["path"]
            seen.add(key)
            info = desktop_info.get(key)
            if info:
                it["name"] = info["name"]
                it["icon"] = info["icon"]
                it["desktop"] = info["desktop"]
                it["hint"] = _APPIMAGE_HINT
        # Zusätzliche AppImage-Pfade aus Desktop-Startern außerhalb der Standardordner
        for path, info in desktop_info.items():
            if path in seen:
                continue
            p = Path(path)
            items.append({
                "id": "appimage:" + path,
                "name": info["name"],
                "path": path,
                "source": "AppImage",
                "kind": "manual",
                "icon": info["icon"],
                "desktop": info["desktop"],
                "has_zsync": p.with_name(p.name + ".zsync").is_file(),
                "manual": True,
                "hint": _APPIMAGE_HINT,
            })
        items.sort(key=lambda it: it["name"].lower())
        return items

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
                   "flatpak_runtime_user": bool|list[str] (Flatpak-Refs),
                   "flatpak_runtime_system": bool|list[str] (Flatpak-Refs),
                   "npm": bool|list[str] (Paketnamen),
                   "cargo": bool|list[str] (Crate-Namen),
                   "rustup": bool|list[str] (Toolchains oder "rustup"),
                   "firmware": bool|list[str] (Geräte-IDs oder "all")}
        Erzeugt je Eintrag einen eigenen Schritt, damit exakt die Auswahl
        installiert wird (kein „alles aktualisieren“).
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
            want_scope = "user" if scope_key == "flatpak_user" else "system"
            if sel is True:
                for it in result.get("flatpak", []):
                    if it.get("scope") == want_scope and it.get("app_id"):
                        plan.append((kind, {"id": str(it["app_id"]), "scope": want_scope}))
            elif isinstance(sel, list):
                known = {str(it.get("app_id")) for it in result.get("flatpak", [])
                         if it.get("scope") == want_scope and it.get("app_id")}
                for app_id in sel:
                    sid = str(app_id)
                    if sid in known:
                        plan.append((kind, {"id": sid, "scope": want_scope}))
        # Flatpak-Laufzeiten (Runtimes): gleiche sichere Update-Schritte, Ziel ist der Ref
        for scope_key, kind in (("flatpak_runtime_user", "flatpak_user_one"),
                                ("flatpak_runtime_system", "flatpak_system_one")):
            sel = selected.get(scope_key)
            if not sel:
                continue
            want_scope = "user" if scope_key == "flatpak_runtime_user" else "system"
            known = {str(it.get("ref")) for it in result.get("flatpak_runtimes", [])
                     if it.get("scope") == want_scope and it.get("ref")}
            refs: list[str] = []
            if sel is True:
                refs = sorted(known)
            elif isinstance(sel, list):
                refs = [str(r) for r in sel if str(r) in known]
            for ref in refs:
                if valid_flatpak_ref(ref) and "/" in ref:
                    plan.append((kind, {"id": ref, "scope": want_scope}))
        # Benutzerwerkzeuge: nur Namen aus dem letzten Prüfergebnis zulassen
        tool_specs = (
            ("npm", "npm_update_one", valid_npm_package),
            ("cargo", "cargo_update_one", valid_cargo_crate),
            ("rustup", "rustup_update_one", valid_rustup_target),
        )
        tool_items = result.get("tools", []) or []
        for source_key, step_kind, validator in tool_specs:
            sel = selected.get(source_key)
            if not sel:
                continue
            known = {str(it.get("name")) for it in tool_items
                     if it.get("source") == source_key and it.get("name")}
            if sel is True:
                names = sorted(known)
            elif isinstance(sel, list):
                names = [str(n) for n in sel if str(n) in known]
            else:
                names = []
            for name in names:
                if validator(name):
                    plan.append((step_kind, {"name": name}))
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
