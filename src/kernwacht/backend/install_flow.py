"""Installations-Ablauf: führt die Update-Pläne Schritt für Schritt aus.

Root-Schritte laufen über den pkexec-Helper, Benutzer-Schritte über den
UserRunner. Teilfehler brechen den Rest nicht ab – jeder Schritt wird mit
freundlicher Beschreibung gemeldet, die UI zeigt technische Details nur
aufklappbar. Ein zentraler Busy-Zustand verhindert parallele Aufträge.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Property, Signal, Slot

from .process_runner import UserRunner
from .standalone import (valid_antigravity_build,
                                   valid_antigravity_target,
                                   valid_antigravity_url,
                                   valid_electron_binary_name,
                                   valid_electron_target,
                                   valid_generic_tar_url,
                                   valid_github_release_url,
                                   valid_llama_sha,
                                   valid_version_string,
                                   valid_zsync_path)
from .privileged_helper import PrivilegedRunner
from .util import (HOME, append_update_log, distro_family, tool_binary,
                   valid_cargo_crate,
                   valid_npm_package, valid_rustup_target)

# Freundliche Beschriftungen für die Anzeige (keine Subkommando-Namen im Haupt-UI)
_HELPER_LABELS = {
    "dnf-upgrade": "Installiere System-Updates …",
    "apt-upgrade": "Installiere System-Updates …",
    "pacman-upgrade": "Installiere System-Updates …",
    "zypper-upgrade": "Installiere System-Updates …",
    "dnf-install": "Installiere App …",
    "dnf-remove": "Entferne App …",
    "dnf-autoremove": "Räume ungenutzte Pakete auf …",
    "dnf-clean-packages": "Leere den Paket-Cache …",
    "flatpak-upgrade-system": "Installiere System-Apps …",
    "flatpak-update-one-system": "Aktualisiere App …",
    "fwupd-update": "Installiere Geräte-Firmware …",
    "fwupd-update-one": "Installiere Geräte-Firmware …",
    "openwhispr-install": "Installiere OpenWhispr (Administratorrechte) …",
    "journal-vacuum": "Bereinige alte Systemprotokolle …",
    "service-restart": "Starte Dienst neu …",
    "reboot": "Starte neu …",
    "configure-passwordless": "Richte Updates ohne Passwort ein …",
}


class InstallController(QObject):
    stepStarted = Signal(str)          # freundliche Beschreibung
    log = Signal(str)                  # eine (technische) Zeile – nur aufgeklappt sichtbar
    stepResult = Signal(str, bool)     # kind, ok
    allDone = Signal("QVariant")           # {"ok": n, "failed": [kinds], "kind": ...}
    busyChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._helper = PrivilegedRunner(self)
        self._runner = UserRunner(self)
        self._rm_queue: list = []
        self._rm_active = False
        self._busy = False
        self._helper.finished.connect(self._on_helper_done)
        self._helper.failedToStart.connect(self._on_helper_failed)
        self._helper.output.connect(self.log.emit)
        self._helper.started.connect(
            lambda sub: self.stepStarted.emit(_HELPER_LABELS.get(sub, "Führe Schritt aus …")))
        self._runner.finished.connect(self._on_runner_done)
        self._runner.output.connect(self.log.emit)
        self._runner.started.connect(self.stepStarted.emit)
        self._queue: list[tuple[str, object]] = []
        self._results = {"ok": 0, "failed": [], "kind": "updates"}
        self._job_kind = "updates"
        self._active_helper_cmd = ""
        self._runner_kind = ""
        self._result_data: dict = {}

    def _get_busy(self) -> bool:
        return self._busy

    busy = Property(bool, _get_busy, notify=busyChanged)

    # ------------------------------------------------------------------ API --
    @Slot("QVariantList", "QVariant")
    def start(self, steps, result_data=None) -> None:
        self._start_with_kind(steps, result_data=result_data, job_kind="updates")

    @Slot("QVariantList", "QVariant", str)
    def start_job(self, steps, result_data=None, job_kind: str = "updates") -> None:
        self._start_with_kind(steps, result_data=result_data, job_kind=job_kind)

    def _start_with_kind(self, steps, result_data=None, job_kind: str = "updates") -> None:
        """steps: Liste von (typ, payload) wie UpdaterService.install_plan."""
        from .util import to_py
        if self._busy:
            # Niemals still verschlucken: UI bekommt sofort ein klares Ergebnis.
            self.log.emit("Ein anderer Vorgang läuft bereits.")
            self.allDone.emit({"ok": 0, "failed": ["busy"], "kind": job_kind or "updates"})
            return
        norm = []
        for s in to_py(steps):
            if isinstance(s, (list, tuple)) and len(s) == 2:
                norm.append((str(s[0]), s[1]))
        self._queue = norm
        self._job_kind = job_kind or "updates"
        self._results = {"ok": 0, "failed": [], "kind": self._job_kind}
        self._result_data = to_py(result_data) if isinstance(result_data, dict) else {}
        self._set_busy(True)
        self._next()

    def _set_busy(self, b: bool) -> None:
        if self._busy != b:
            self._busy = b
            self.busyChanged.emit(b)

    @Slot("QVariant", "QVariant", bool)
    def start_uninstall(self, app, preview, delete_data: bool) -> None:
        """Komplette, saubere Deinstallation inkl. Abhängigkeits-Bereinigung."""
        from .util import to_py
        app = to_py(app) if isinstance(app, dict) else {}
        preview = to_py(preview) if isinstance(preview, dict) else {}
        steps: list[tuple[str, object]] = []
        if app.get("source") == "Flatpak":
            steps.append(("flatpak_uninstall",
                          {"id": app.get("app_id"), "scope": app.get("scope", "user")}))
            steps.append(("flatpak_unused", None))
        else:
            pkg = app.get("pkg")
            if pkg:
                steps.append(("dnf_remove", [pkg]))
                steps.append(("autoremove", None))
            elif app.get("source") == "Lokal" and app.get("desktop"):
                steps.append(("rm", [app["desktop"]]))
        if delete_data and preview.get("data_paths"):
            for dp in preview["data_paths"]:
                path = dp.get("path")
                if path and not any(s[0] == "rm" and path in (s[1] or []) for s in steps):
                    steps.append(("rm", [path]))
        self._start_with_kind(steps, job_kind="uninstall")

    @Slot("QVariant", bool)
    def start_uninstall_batch(self, preview, delete_data: bool) -> None:
        """Deinstalliert mehrere ausgewählte Apps inkl. gemeinsamer Abhängigkeits-Bereinigung."""
        from .util import to_py
        preview = to_py(preview) if isinstance(preview, dict) else {}
        apps = preview.get("removable_apps") or []
        if not apps:
            return
        steps: list[tuple[str, object]] = []
        dnf_pkgs: list[str] = []
        has_flatpak = False
        rm_paths: list[str] = []
        for app in apps:
            if app.get("source") == "Flatpak":
                has_flatpak = True
                steps.append(("flatpak_uninstall", {
                    "id": app.get("app_id"),
                    "scope": app.get("scope", "user"),
                }))
            else:
                pkg = app.get("pkg")
                if pkg and pkg not in dnf_pkgs:
                    dnf_pkgs.append(pkg)
                elif app.get("source") == "Lokal" and app.get("desktop"):
                    rm_paths.append(app["desktop"])
        if has_flatpak:
            steps.append(("flatpak_unused", None))
        if dnf_pkgs:
            steps.append(("dnf_remove", dnf_pkgs))
            steps.append(("autoremove", None))
        if delete_data and preview.get("data_paths"):
            for dp in preview["data_paths"]:
                path = dp.get("path")
                if path and path not in rm_paths:
                    rm_paths.append(path)
        for path in rm_paths:
            steps.append(("rm", [path]))
        self._start_with_kind(steps, job_kind="uninstall")

    @Slot(str, str, str)
    def start_install_app(self, source: str, app_id: str, remote: str = "flathub") -> None:
        """Installiert eine ausgewählte App (Flatpak als Benutzer oder Fedora-Paket via pkexec)."""
        from .util import valid_flatpak_ref, valid_pkg_name
        if source == "Flatpak":
            if not valid_flatpak_ref(app_id) or not re.match(r"^[A-Za-z0-9._-]+$", remote or "flathub"):
                self.allDone.emit({"ok": 0, "failed": ["flatpak_install"], "kind": "app_install"})
                return
            self._start_with_kind([("flatpak_install", {"id": app_id, "remote": remote or "flathub"})], job_kind="app_install")
        elif source == "Fedora":
            if not valid_pkg_name(app_id):
                self.allDone.emit({"ok": 0, "failed": ["dnf_install"], "kind": "app_install"})
                return
            self._start_with_kind([("dnf_install", [app_id])], job_kind="app_install")

    @Slot(str, str, str, str)
    def update_single(self, source: str, target: str, scope: str, name: str = "") -> None:
        """Aktualisiert genau eine App (aus der Apps-Ansicht)."""
        from .util import valid_flatpak_ref, valid_pkg_name
        label = name or "App"
        if source == "Flatpak":
            if not valid_flatpak_ref(target):
                self.allDone.emit({"ok": 0, "failed": ["flatpak_update_one"], "kind": "app_install"})
                return
            if (scope or "user") == "system":
                self._start_with_kind([("flatpak_system_one", {"id": target, "scope": "system", "name": label})],
                                       job_kind="app_install")
            else:
                self._start_with_kind([("flatpak_user_one", {"id": target, "scope": "user", "name": label})],
                                       job_kind="app_install")
        else:
            if not valid_pkg_name(target):
                self.allDone.emit({"ok": 0, "failed": ["dnf"], "kind": "app_install"})
                return
            self._start_with_kind([("dnf", [target])], job_kind="app_install")

    def _next(self) -> None:
        if not self._queue:
            self._set_busy(False)
            self.allDone.emit(dict(self._results))
            return
        kind, payload = self._queue.pop(0)
        if kind == "dnf":
            pkgs = [str(p) for p in (payload or [])]
            fam = distro_family()
            if fam == "apt":
                self._start_helper("apt-upgrade", pkgs)
            elif fam == "pacman":
                # Arch verlangt immer das vollständige -Syu (keine Teil-Upgrades)
                self._start_helper("pacman-upgrade", [])
            elif fam == "zypper":
                self._start_helper("zypper-upgrade", pkgs)
            else:
                self._start_helper("dnf-upgrade", pkgs)
        elif kind == "dnf_install":
            pkgs = payload or []
            self._start_helper("dnf-install", [str(p) for p in pkgs])
        elif kind == "flatpak_user":
            self._runner.start("flatpak", ["update", "--user", "--assumeyes"], "Aktualisiere deine Apps …")
        elif kind == "flatpak_user_one":
            app_id = (payload or {}).get("id", "")
            name = (payload or {}).get("name", "")
            if app_id:
                label = f"Aktualisiere {name} …" if name else "Aktualisiere App …"
                self._runner.start("flatpak", ["update", "--user", "--assumeyes", app_id], label)
            else:
                self._next()
        elif kind == "flatpak_install":
            remote = (payload or {}).get("remote", "flathub")
            app_id = (payload or {}).get("id", "")
            if app_id:
                self._runner.start("flatpak", ["install", "--user", "--assumeyes", remote, app_id],
                                   "Installiere App …")
            else:
                self._next()
        elif kind == "flatpak_system":
            self._start_helper("flatpak-upgrade-system", [])
        elif kind == "flatpak_system_one":
            app_id = (payload or {}).get("id", "")
            if app_id:
                self._start_helper("flatpak-update-one-system", [app_id])
            else:
                self._next()
        elif kind == "npm_update_one":
            name = str((payload or {}).get("name", ""))
            exe = tool_binary("npm")
            if valid_npm_package(name) and exe:
                self._runner_kind = kind
                if not self._runner.start(exe, ["install", "-g", "--no-fund", "--no-audit",
                                               f"{name}@latest"],
                                          f"Aktualisiere npm-Werkzeug {name} …"):
                    self._runner_kind = ""
                    self._record(kind, False)
                    self._next()
            else:
                self.log.emit(f"npm-Werkzeug nicht verfügbar oder ungültig: {name}")
                self._record(kind, False)
                self._next()
        elif kind == "cargo_update_one":
            name = str((payload or {}).get("name", ""))
            exe = tool_binary("cargo")
            if valid_cargo_crate(name) and exe:
                self._runner_kind = kind
                if not self._runner.start(exe, ["install", "--force", name],
                                          f"Aktualisiere Cargo-Werkzeug {name} …"):
                    self._runner_kind = ""
                    self._record(kind, False)
                    self._next()
            else:
                self.log.emit(f"Cargo-Werkzeug nicht verfügbar oder ungültig: {name}")
                self._record(kind, False)
                self._next()
        elif kind == "rustup_update_one":
            name = str((payload or {}).get("name", ""))
            exe = tool_binary("rustup")
            if valid_rustup_target(name) and exe:
                args = ["self", "update"] if name == "rustup" else ["update", name]
                label = ("Aktualisiere rustup …" if name == "rustup"
                         else f"Aktualisiere Rust-Toolchain {name} …")
                self._runner_kind = kind
                if not self._runner.start(exe, args, label):
                    self._runner_kind = ""
                    self._record(kind, False)
                    self._next()
            else:
                self.log.emit(f"rustup nicht verfügbar oder ungültiges Ziel: {name}")
                self._record(kind, False)
                self._next()
        elif kind == "standalone_update_one":
            payload = payload or {}
            app = str(payload.get("app", ""))
            url = str(payload.get("url", ""))
            build = str(payload.get("build", ""))
            target = str(payload.get("dir") or payload.get("target", ""))
            name = str(payload.get("name", "") or "Google Antigravity")
            script = self._standalone_script()
            if (app == "antigravity" and script is not None
                    and valid_antigravity_url(url) and valid_antigravity_build(build)
                    and valid_antigravity_target(target)):
                self._runner_kind = kind
                label = f"Aktualisiere {name} …"
                if not self._runner.start(
                        sys.executable,
                        [str(script), "--app", "antigravity", "--url", url,
                         "--build", build, "--dir", target],
                        label):
                    self._runner_kind = ""
                    self._record(kind, False)
                    self._next()
            else:
                self.log.emit("Eigenständige App konnte nicht aktualisiert werden "
                              "(ungültige Angaben oder Skript fehlt).")
                self._record(kind, False)
                self._next()
        elif kind == "electron_stage_one":
            payload = payload or {}
            url = str(payload.get("url", ""))
            version = str(payload.get("version", ""))
            binary = str(payload.get("binary", ""))
            repo = str(payload.get("repo", ""))
            name = str(payload.get("name", "") or "App")
            if (valid_version_string(version) and valid_electron_binary_name(binary)
                    and self._electron_url_ok(url, repo)):
                self._start_standalone(
                    ["--app", "electron-stage", "--appkey", "openwhispr",
                     "--url", url, "--version", version, "--binary", binary,
                     "--repo", repo],
                    f"Bereite {name} vor (Download und Prüfung) …", kind)
            else:
                self.log.emit(f"Vorbereitung nicht möglich (ungültige Angaben): {name}")
                self._record(kind, False)
                self._next()
        elif kind == "openwhispr_install":
            version = str((payload or {}).get("version", ""))
            if re.fullmatch(r"\d+\.\d+\.\d+", version):
                self._start_helper("openwhispr-install", [version])
            else:
                self.log.emit("OpenWhispr: ungültige Version.")
                self._record("openwhispr-install", False)
                self._next()
        elif kind == "electron_update_one":
            payload = payload or {}
            url = str(payload.get("url", ""))
            version = str(payload.get("version", ""))
            binary = str(payload.get("binary", ""))
            target = str(payload.get("dir") or "")
            repo = str(payload.get("repo", ""))
            name = str(payload.get("name", "") or "App")
            if (valid_version_string(version) and valid_electron_binary_name(binary)
                    and valid_electron_target(target)
                    and self._electron_url_ok(url, repo)):
                self._start_standalone(
                    ["--app", "electron", "--url", url, "--dir", target,
                     "--binary", binary, "--version", version, "--repo", repo],
                    f"Aktualisiere {name} …", kind)
            else:
                self.log.emit(f"Aktualisierung nicht möglich (ungültige Angaben): {name}")
                self._record(kind, False)
                self._next()
        elif kind == "llamacpp_update_one":
            sha = str((payload or {}).get("sha", ""))
            if valid_llama_sha(sha):
                self._start_standalone(
                    ["--app", "llamacpp", "--sha", sha],
                    "Aktualisiere llama.cpp (Neubau, kann dauern) …", kind)
            else:
                self.log.emit("llama.cpp: ungültiger Commit.")
                self._record(kind, False)
                self._next()
        elif kind == "appimage_update_one":
            zp = str((payload or {}).get("zsync", ""))
            name = str((payload or {}).get("name", "") or "AppImage")
            if valid_zsync_path(zp):
                self._start_standalone(
                    ["--app", "appimage", "--zsync", zp],
                    f"Aktualisiere {name} …", kind)
            else:
                self.log.emit(f"AppImage nicht aktualisierbar (ungültige Datei): {name}")
                self._record(kind, False)
                self._next()
        elif kind == "firmware":
            self._start_helper("fwupd-update", [])
        elif kind == "firmware_one":
            fid = (payload or {}).get("id", "")
            if fid:
                self._start_helper("fwupd-update-one", [fid])
            else:
                self._start_helper("fwupd-update", [])
        elif kind == "autoremove":
            self._start_helper("dnf-autoremove", [])
        elif kind == "dnf_remove":
            self._start_helper("dnf-remove", [str(p) for p in (payload or [])])
        elif kind == "dnf_clean":
            self._start_helper("dnf-clean-packages", [])
        elif kind == "journal":
            self._start_helper("journal-vacuum", [])
        elif kind == "flatpak_uninstall":
            scope = (payload or {}).get("scope", "user")
            app_id = (payload or {}).get("id", "")
            if app_id:
                self._runner.start("flatpak", ["uninstall", f"--{scope}", "--assumeyes", app_id],
                                   "Entferne App …")
            else:
                self._next()
        elif kind == "flatpak_unused":
            self._runner.start("flatpak", ["uninstall", "--unused", "--user", "--assumeyes"],
                               "Räume ungenutzte Laufzeiten auf …")
        elif kind == "rm":
            paths = payload or []
            self._rm_queue = list(paths)
            self._rm_next()
        elif kind == "trash":
            from .util import AsyncTask
            from .cleaner import CleanerService
            self.stepStarted.emit("Leere den Papierkorb …")
            task = AsyncTask(CleanerService().clean_trash)
            self._trash_task = task
            task.signals.done.connect(lambda ok: (self._record("trash", bool(ok)), self._next()))
            task.signals.error.connect(lambda _e: (self._record("trash", False), self._next()))
            task.start()
        else:
            self.log.emit(f"Unbekannter Schritt {kind} – übersprungen.")
            self._next()

    def _rm_next(self) -> None:
        paths = getattr(self, "_rm_queue", [])
        if not paths:
            self._rm_active = False
            self._record("rm", True)
            self._next()
            return
        path = paths.pop(0)
        p = Path(path)
        home = Path.home().resolve()
        try:
            ok = p.is_absolute() and str(p.resolve()).startswith(str(home) + os.sep)
        except OSError:
            ok = False
        if not ok:
            self.log.emit(f"Übersprungen (Pfad nicht im Benutzerordner): {path}")
            self._rm_next()
            return
        self._rm_active = True
        self._runner.start("rm", ["-rf", str(p)], f"Entferne {Path(path).name} …")

    def _start_standalone(self, script_args: list[str], label: str, kind: str) -> None:
        """Startet das Standalone-Skript (ohne Shell) als einen Schritt."""
        script = self._standalone_script()
        if script is None:
            self.log.emit("Das Update-Skript wurde nicht gefunden.")
            self._record(kind, False)
            self._next()
            return
        self._runner_kind = kind
        if not self._runner.start(sys.executable,
                                  [str(script), *script_args], label):
            self._runner_kind = ""
            self._record(kind, False)
            self._next()

    @staticmethod
    def _electron_url_ok(url: str, repo: str) -> bool:
        if repo:
            parts = repo.split("/")
            return (len(parts) == 2
                    and valid_github_release_url(url, parts[0], parts[1]))
        return valid_generic_tar_url(url)

    def _standalone_script(self) -> Path | None:
        """Findet das Standalone-Update-Skript (Repo, flache Kopie, System)."""
        here = Path(__file__).resolve()
        candidates = [
            Path("/usr/libexec/kernwacht-standalone-update.py"),
            HOME / ".local" / "share" / "kernwacht" / "kernwacht-standalone-update.py",
            here.parent.parent / "data" / "kernwacht-standalone-update.py",
            here.parent.parent / "kernwacht-standalone-update.py",
            here.parent.parent.parent / "data" / "kernwacht-standalone-update.py",
        ]
        for cand in candidates:
            try:
                if cand.is_file():
                    return cand
            except OSError:
                continue
        return None

    def _start_helper(self, subcommand: str, args: list[str]) -> None:
        self._active_helper_cmd = subcommand
        started = self._helper.start(subcommand, args)
        if not started and not self._helper.isRunning():
            # build_argv-Fehler wurde bereits synchron als finished gemeldet;
            # falls nicht (z. B. Runner war schon belegt), hier sauber abschließen.
            if self._active_helper_cmd == subcommand:
                self._active_helper_cmd = ""
                self._record(subcommand, False)
                self._next()

    def _on_helper_done(self, code: int, name: str) -> None:
        # Nur Schritte dieses Controllers abrechnen (der Backend-Helper für
        # Einstellungen läuft über ein eigenes PrivilegedRunner-Objekt).
        if name != self._active_helper_cmd and self._active_helper_cmd:
            return
        self._active_helper_cmd = ""
        ok = code == 0
        self._record(name, ok)
        self._next()

    def _on_helper_failed(self, msg: str) -> None:
        name = self._active_helper_cmd or "helper"
        self._active_helper_cmd = ""
        self.log.emit(msg)
        self._record(name, False)
        self._next()

    def _on_runner_done(self, code: int, label: str) -> None:
        if getattr(self, "_rm_active", False):
            # rm-Schritte werden gesammelt in _rm_next abgerechnet
            self._rm_next()
            return
        ok = code == 0
        if getattr(self, "_runner_kind", ""):
            key = self._runner_kind
            self._runner_kind = ""
            self._record(key, ok)
            self._next()
            return
        if label.startswith("Entferne App"):
            key = "flatpak_uninstall"
        elif label.startswith("Installiere App"):
            key = "flatpak_install"
        elif label.startswith("Aktualisiere deine Apps"):
            key = "flatpak_user"
        elif label.startswith("Aktualisiere"):
            key = "flatpak_user_one"
        else:
            key = {"Räume ungenutzte Laufzeiten auf …": "flatpak_unused"}.get(label, label)
        self._record(key, ok)
        self._next()

    def _record(self, kind: str, ok: bool) -> None:
        if ok:
            self._results["ok"] += 1
            counts = {
                "dnf": "Systempakete",
                "dnf-upgrade": "Systempakete",
                "apt-upgrade": "Systempakete",
                "pacman-upgrade": "Systempakete",
                "zypper-upgrade": "Systempakete",
                "dnf-install": "App installiert",
                "flatpak_user": "Apps",
                "flatpak_user_one": "Apps",
                "flatpak_install": "App installiert",
                "flatpak_system": "Apps (System)",
                "flatpak_system_one": "Apps (System)",
                "flatpak-upgrade-system": "Apps (System)",
                "firmware": "Firmware",
                "firmware_one": "Firmware",
                "fwupd-update": "Firmware",
                "fwupd-update-one": "Firmware",
                "npm_update_one": "npm-Werkzeuge",
                "cargo_update_one": "Cargo-Werkzeuge",
                "rustup_update_one": "Rust-Toolchains",
                "standalone_update_one": "Eigenständige Apps",
                "electron_update_one": "Eigenständige Apps",
                "openwhispr-install": "OpenWhispr",
                "llamacpp_update_one": "llama.cpp",
                "appimage_update_one": "AppImages",
            }
            if kind == "electron_stage_one":
                pass  # Teilschritt der OpenWhispr-Installation – keine eigene Zählung
            elif kind in counts:
                append_update_log({"source": counts[kind], "count": 1})
            else:
                append_update_log({"source": kind, "count": 0})
        else:
            self._results["failed"].append(kind)
        self.stepResult.emit(kind, ok)
