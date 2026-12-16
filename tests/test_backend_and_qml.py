"""Integrations- und Regressionstests für Backend-Logik, QML-Views und CLI-Checks."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QQC2_STYLE", "Basic")
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication([])
    yield app


def test_settings_pythonpath_and_timer_intervals(tmp_path, monkeypatch):
    from kernwacht.backend import settings as st_mod

    monkeypatch.setattr(st_mod, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(st_mod, "USER_SYSTEMD", tmp_path / "systemd-user")
    monkeypatch.setattr(st_mod.subprocess, "run", lambda *a, **kw: None)

    svc = st_mod.SettingsService()
    py_path = svc._pythonpath()
    assert not py_path.endswith("/src/src")
    assert (Path(py_path) / "kernwacht" / "main.py").exists()

    for key, expected in (("12h", "OnCalendar=*-*-* 00,12:00:00"),
                          ("daily", "OnCalendar=daily"),
                          ("weekly", "OnCalendar=weekly")):
        svc._cfg["auto_check"] = True
        svc._cfg["background_interval"] = key
        svc.apply_background_check()
        timer_txt = svc._timer_path().read_text(encoding="utf-8")
        assert expected in timer_txt

    # Manuell = kein Hintergrund-Timer (Datei wird nicht neu geschrieben)
    svc._timer_path().unlink(missing_ok=True)
    svc._cfg["background_interval"] = "manual"
    svc.apply_background_check()
    assert not svc._timer_path().exists()


def test_monitor_populates_procs_before_tick(qapp):
    from kernwacht.backend.monitor import MonitorService

    mon = MonitorService()
    seen = []
    mon.tick.connect(lambda snap: seen.append(list(snap.get("procs", []))))
    mon._collect()
    assert len(seen) == 1
    assert len(seen[0]) > 0


def test_backend_process_safety_and_launch(qapp, monkeypatch, tmp_path):
    from PySide6.QtCore import QProcess
    from kernwacht.main import Backend

    b = Backend()
    assert b.renice(0, 10) is False
    assert b.renice(1, 10) is False
    assert b.renice(-5, 10) is False
    assert b.renice(os.getpid(), 99) is False
    assert b.killProc(0, False) is False
    assert b.killProc(1, True) is False
    assert b.killProc(-1, True) is False

    launched = []
    monkeypatch.setattr(QProcess, "startDetached", lambda prog, args=None: (launched.append((prog, args)) or True, 123))

    assert b.launchApp("Flatpak", "bad;ref", "user") is False
    assert b.launchApp("Flatpak", "org.mozilla.firefox", "user") is True
    assert launched[-1] == ("flatpak", ["run", "org.mozilla.firefox"])

    desktop = tmp_path / "demo.desktop"
    desktop.write_text("[Desktop Entry]\nType=Application\nName=Demo\nExec=/bin/true %U\n", encoding="utf-8")
    assert b.launchApp("Lokal", str(desktop), "user") is True
    assert launched[-1][0] in ("gio", "gtk-launch")

    assert b.launchApp("Systempaket", "/bin/true %U", "system") is True
    assert launched[-1] == ("/bin/true", [])


def test_install_controller_failed_to_start_does_not_hang(qapp):
    from kernwacht.backend.install_flow import InstallController

    ctrl = InstallController()
    done = []
    ctrl.allDone.connect(done.append)

    ctrl._busy = True
    ctrl._job_kind = "clean"
    ctrl._results = {"ok": 0, "failed": [], "kind": "clean"}
    ctrl._active_helper_cmd = "dnf-clean-packages"
    ctrl._on_helper_failed("Abgebrochen")

    assert ctrl.busy is False
    assert len(done) == 1
    assert done[0]["kind"] == "clean"
    assert "dnf-clean-packages" in done[0]["failed"]


def test_install_controller_uninstall_local_desktop(qapp, tmp_path):
    from kernwacht.backend.install_flow import InstallController

    ctrl = InstallController()
    started = []
    ctrl.start_job = lambda steps, result_data=None, job_kind="updates": started.append((steps, job_kind))
    ctrl._start_with_kind = lambda steps, result_data=None, job_kind="updates": started.append((steps, job_kind))

    desktop = tmp_path / "my.desktop"
    desktop.write_text("[Desktop Entry]\n", encoding="utf-8")
    ctrl.start_uninstall(
        {"source": "Lokal", "pkg": None, "desktop": str(desktop)},
        {"data_paths": [{"path": str(desktop), "size": 10}]},
        True,
    )
    assert started == [([("rm", [str(desktop)])], "uninstall")]


def test_app_manager_uninstall_preview_edge_cases(qapp, tmp_path):
    from kernwacht.backend.app_manager import AppManagerService

    mgr = AppManagerService()
    res_sys = mgr.uninstall_preview({"name": "Mystery", "source": "Systempaket", "pkg": None})
    assert res_sys["blocked_by"]

    res_prot = mgr.uninstall_preview({"name": "Systemd", "source": "Systempaket", "pkg": "systemd"})
    assert res_prot["blocked_by"]

    local_dp = tmp_path / "local.desktop"
    local_dp.write_text("[Desktop Entry]\nType=Application\nName=Local\n", encoding="utf-8")
    res_loc = mgr.uninstall_preview({"name": "Local", "source": "Lokal", "pkg": None, "desktop": str(local_dp)})
    assert res_loc["blocked_by"] == []
    assert any(d["path"] == str(local_dp) for d in res_loc["data_paths"])


def test_icon_provider_resolves_system_icons(qapp):
    from kernwacht.backend.icon_provider import resolve_icon

    for ic in (
        "system-software-update",
        "view-grid",
        "utilities-system-monitor",
        "user-trash",
        "configure",
        "application-x-executable",
    ):
        resolved = resolve_icon(ic)
        assert resolved is not None, f"Icon nicht gefunden: {ic}"
        assert Path(resolved).is_file()


def test_icon_provider_runtime_tools_and_normalization(qapp):
    from kernwacht.backend.icon_provider import (
        normalize_icon_name, resolve_icon, _fallback_icon_for,
    )

    assert normalize_icon_name("runtime/org.freedesktop.Platform/x86_64/25.08") == \
        "org.freedesktop.Platform"
    assert normalize_icon_name("org.gnome.Platform/x86_64/47") == "org.gnome.Platform"
    assert normalize_icon_name("org.gnome.Nautilus.desktop") == "org.gnome.Nautilus"
    assert normalize_icon_name("firefox.png") == "firefox"
    assert normalize_icon_name("  ") == ""

    assert _fallback_icon_for("org.freedesktop.Platform") == "application-x-addon"
    assert _fallback_icon_for("org.freedesktop.Platform.GL") == "video-display"
    assert _fallback_icon_for("npm") == "package-x-generic"
    assert _fallback_icon_for("cargo-audit") == "text-x-rust"
    assert _fallback_icon_for("code") == "vscode"

    for name in (
        "runtime/org.freedesktop.Platform/x86_64/25.08",
        "org.freedesktop.Sdk",
        "org.gtk.Gtk3theme.Breeze",
        "npm",
        "cargo-audit",
        "code",
    ):
        resolved = resolve_icon(name)
        assert resolved is not None, f"Icon nicht gefunden: {name}"
        assert Path(resolved).is_file()


def test_backend_icon_cache_clears_on_theme_and_refresh(qapp, monkeypatch):
    from kernwacht.main import Backend

    b = Backend()
    b._icons_ready = True
    b._icon_url_cache = {}
    url = b.iconUrlThemed("npm", False)
    assert url.startswith("file://")
    assert ("npm", False) in b._icon_url_cache
    rev = b.iconRevision

    # Theme-Wechsel leert den Cache und erhöht die Revision
    b.settings._cfg["theme"] = "dark" if (b.settings.value("theme") or "dark") == "light" else "light"
    b.settings.changed.emit()
    assert b._icon_url_cache == {}
    assert b.iconRevision == rev + 1

    # Neuer Cache-Eintrag nach dem Wechsel
    assert b.iconUrlThemed("npm", True).startswith("file://")
    b._on_icons_preloaded()
    assert b._icon_url_cache == {}
    assert b.iconRevision == rev + 2


def test_install_controller_tool_steps_and_validation(qapp, monkeypatch):
    from kernwacht.backend import install_flow as flow
    from kernwacht.backend.install_flow import InstallController

    monkeypatch.setattr(flow, "tool_binary", lambda name: f"/fake/bin/{name}")
    ctrl = InstallController()
    started = []

    def fake_start(exe, args, label):
        started.append((exe, args, label))
        return True

    ctrl._runner.start = fake_start
    ctrl._busy = True
    ctrl._queue = [
        ("npm_update_one", {"name": "npm"}),
        ("npm_update_one", {"name": "evil; rm -rf /"}),
        ("cargo_update_one", {"name": "cargo-audit"}),
        ("rustup_update_one", {"name": "stable-x86_64-unknown-linux-gnu"}),
        ("rustup_update_one", {"name": "rustup"}),
    ]
    ctrl._results = {"ok": 0, "failed": [], "kind": "updates"}
    ctrl._runner_kind = ""
    ctrl._next()
    # Erster gültiger Schritt startet den Runner und wartet auf dessen Signal
    assert started[-1] == ("/fake/bin/npm", ["install", "-g", "--no-fund", "--no-audit", "npm@latest"],
                           "Aktualisiere npm-Werkzeug npm …")
    ctrl._on_runner_done(0, started[-1][2])
    # Ungültiger Name startet keinen Prozess, wird als Fehlschlag gezählt und übersprungen
    assert ctrl._results["failed"] == ["npm_update_one"]
    assert started[-1] == ("/fake/bin/cargo", ["install", "--force", "cargo-audit"],
                           "Aktualisiere Cargo-Werkzeug cargo-audit …")
    ctrl._on_runner_done(0, started[-1][2])
    assert started[-1] == ("/fake/bin/rustup", ["update", "stable-x86_64-unknown-linux-gnu"],
                           "Aktualisiere Rust-Toolchain stable-x86_64-unknown-linux-gnu …")
    ctrl._on_runner_done(0, started[-1][2])
    assert started[-1] == ("/fake/bin/rustup", ["self", "update"], "Aktualisiere rustup …")
    ctrl._on_runner_done(0, started[-1][2])
    assert ctrl.busy is False
    assert ctrl._results["ok"] == 4
    assert len(started) == 4


def test_qml_all_views_and_signals_zero_warnings(qapp):
    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtQml import QQmlApplicationEngine
    from kernwacht.main import Backend

    msgs: list[str] = []
    prev = qInstallMessageHandler(lambda t, c, m: msgs.append(f"{t.name}: {m}"))
    try:
        b = Backend()
        eng = QQmlApplicationEngine()
        qml_dir = SRC_DIR / "kernwacht" / "qml"
        eng.addImportPath(str(qml_dir))
        eng.rootContext().setContextProperty("backend", b)
        eng.load(str(qml_dir / "Main.qml"))

        assert eng.rootObjects(), "Main.qml konnte nicht geladen werden"
        root = eng.rootObjects()[0]

        for idx in range(4):
            root.setProperty("currentIndex", idx)
            qapp.processEvents()

        # Task-Manager (Index 2): Monitor-Tick + App-Gruppen + Hinweis-Banner
        root.setProperty("currentIndex", 2)
        qapp.processEvents()
        b.monitor._collect()
        qapp.processEvents()
        b._insights = [{
            "id": "mem-pressure", "severity": "warn",
            "title": "Arbeitsspeicher wird knapp",
            "text": "Demo braucht gerade ungewöhnlich viel Arbeitsspeicher (ca. 8,0 GB).",
            "actions": [],
        }]
        b.insightsChanged.emit(b._insights)
        qapp.processEvents()

        # Updates (Index 0, Startseite) mit gefülltem Ergebnis: App-, System- und Firmware-Gruppe
        root.setProperty("currentIndex", 0)
        qapp.processEvents()
        b.updates._on_checked({
            "ts": 1796540000, "total": 11, "errors": [],
            "dnf": [
                {"name": "firefox.x86_64", "version": "136.0-1.fc45", "current": "135.0",
                 "is_app": True, "app_name": "Firefox", "icon": "firefox", "size": 60 * 1024 * 1024},
                {"name": "openssl.x86_64", "version": "3.5-1.fc45", "security": True, "size": 2 * 1024 * 1024},
            ],
            "flatpak": [{"app_id": "org.localsend.localsend_app", "name": "LocalSend",
                         "version": "1.19.0", "current": "1.18.0", "scope": "user", "size": ""}],
            "flatpak_runtimes": [{
                "id": "flatpak-runtime:user:org.freedesktop.Platform/x86_64/25.08",
                "ref": "org.freedesktop.Platform/x86_64/25.08",
                "app_id": "org.freedesktop.Platform", "name": "Freedesktop Platform",
                "version": "25.08.2", "current": "25.08.1", "scope": "user", "origin": "flathub",
            }],
            "tools": [
                {"id": "npm:npm", "name": "npm", "current": "11.20.0", "version": "12.2.3",
                 "source": "npm", "icon": "package-x-generic"},
                {"id": "cargo:cargo-audit", "name": "cargo-audit", "current": "0.22.2",
                 "version": "0.23.0", "source": "cargo", "icon": "text-x-rust"},
                {"id": "rustup:stable-x86_64-unknown-linux-gnu",
                 "name": "stable-x86_64-unknown-linux-gnu", "current": "1.99.1",
                 "version": "1.100.1", "source": "rustup", "icon": "text-x-rust"},
            ],
            "standalone": [
                {"id": "standalone:antigravity", "name": "Google Antigravity",
                 "current": "2.40.0", "version": "2.41.1", "source": "antigravity",
                 "app": "antigravity", "manual": False, "icon": "antigravity",
                 "url": "https://storage.googleapis.com/antigravity-public/antigravity-hub/2.41.1-6030960702128128/linux-x64/Antigravity.tar.gz",
                 "build": "2.41.1-6030960702128128", "dir": "/opt/antigravity"},
                {"id": "standalone:open-whispr", "name": "OpenWhispr",
                 "current": "1.12.5", "version": "1.12.7", "source": "github",
                 "app": "open-whispr", "manual": False, "needs_root": True,
                 "appkey": "openwhispr", "binary": "open-whispr", "icon": "open-whispr",
                 "asset_url": "https://github.com/OpenWhispr/openwhispr/releases/download/v1.12.7/OpenWhispr-1.12.7-linux-x64.tar.gz",
                 "asset_name": "OpenWhispr-1.12.7-linux-x64.tar.gz",
                 "repo": "OpenWhispr/openwhispr", "dir": "/opt/OpenWhispr"},
                {"id": "standalone:llama.cpp", "name": "llama.cpp (Werkzeuge)",
                 "current": "87fc32a", "version": "3f380df", "source": "llamacpp",
                 "app": "llama.cpp", "manual": False, "icon": "llama-server",
                 "sha": "3f380dfaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
                {"id": "standalone:demoapp", "name": "DemoApp",
                 "current": "1.0", "version": "2.0", "source": "github",
                 "app": "demoapp", "manual": True, "icon": "demoapp",
                 "url": "https://github.com/demo/demoapp/releases",
                 "hint": "Neue Version gefunden. Öffne die App und suche nach Updates."},
            ],
            "appimages": [{
                "id": "appimage:/home/demo/Applications/Demo.AppImage",
                "name": "Demo", "path": "/home/demo/Applications/Demo.AppImage",
                "manual": True, "has_zsync": False,
            }],
            "skipped": ["snap (nicht installiert)"],
            "firmware": [{"name": "System Firmware", "current": "1.0", "release": "1.1", "id": "fw1"}],
            "reboot": True,
        })
        qapp.processEvents()
        b.history.timelineDone.emit([{
            "ts": 1796541000, "date": "13.12.2026 12:20", "kind": "Kernwacht",
            "title": "Systempakete aktualisiert", "count": 4, "detail": "",
        }])
        qapp.processEvents()

        # Apps (Index 1): scan & preview
        root.setProperty("currentIndex", 1)
        qapp.processEvents()
        b.apps.scanDone.emit({
            "apps": [{
                "id": "demo", "app_id": "demo", "name": "Demo App", "comment": "Test",
                "version": "1.0", "source": "Flatpak", "scope": "user",
                "icon": "application-x-executable", "size_kb": 512, "pkg": None,
                "desktop": None, "exec": "org.demo.App", "data_paths": [],
                "safety": "safe", "safety_reason": "Isolierte App – kann sicher entfernt werden.",
                "system_component": False,
            }, {
                "id": "sys-dolphin", "app_id": "org.kde.dolphin", "name": "Dolphin", "comment": "Dateimanager",
                "version": "25.0", "source": "Systempaket", "scope": "system",
                "icon": "system-file-manager", "size_kb": 4096, "pkg": "dolphin",
                "desktop": "/usr/share/applications/org.kde.dolphin.desktop", "exec": "dolphin", "data_paths": [],
                "safety": "critical", "safety_reason": "Wichtige Systemkomponente – nicht löschen.",
                "system_component": True,
            }],
            "counts": {"Flatpak": 1, "Systempaket": 1},
        })
        b.previewDone.emit({
            "app": "Demo App", "blocked_by": [], "packages": [], "orphans_hint": 0,
            "data_paths": [{"path": "/tmp/demo", "kind": "Flatpak-Daten", "size": 2048}],
            "data_size": 2048, "flatpak_unused": False,
        })
        b.batchPreviewDone.emit({
            "count": 2, "removable_count": 1, "removable_apps": [],
            "blocked": [{"name": "Systemd", "reasons": ["systemd"]}],
            "blocked_by": ["Systemd (systemd)"],
            "data_paths": [{"path": "/tmp/demo", "kind": "Flatpak-Daten", "size": 2048}],
            "data_size": 2048,
        })
        qapp.processEvents()

        # Einstellungen (Index 3): Aufräumen sizesDone & allDone
        root.setProperty("currentIndex", 3)
        qapp.processEvents()
        b.cleaner.sizesDone.emit({
            "items": [
                {"id": "dnf-cache", "name": "Paket-Cache", "desc": "Test", "size": 4096, "selected_default": True, "helper": "dnf-clean-packages"},
                {"id": "trash", "name": "Papierkorb", "desc": "Test", "size": 2048, "selected_default": False, "helper": None},
            ],
            "top_caches": [],
            "total": 6144,
        })
        b.installer.allDone.emit({"ok": 1, "failed": [], "kind": "clean"})
        qapp.processEvents()

        # SettingsView timerStateChanged, Polkit- & Passwortfrei-Zustand, Reduced Motion
        b.settings.timerStateChanged.emit()
        b.passwordlessStateChanged.emit()
        b.passwordlessFinished.emit(True)
        # Reduced Motion + Theme-Wechsel über changed-Signal (ohne Datei zu schreiben)
        b.settings._cfg["reduce_motion"] = True
        b.settings.changed.emit()
        qapp.processEvents()
        b.settings._cfg["reduce_motion"] = False
        b.settings._cfg["theme"] = "light"
        b.settings.changed.emit()
        qapp.processEvents()
        b.settings._cfg["theme"] = "dark"
        b.settings.changed.emit()
        qapp.processEvents()

        assert msgs == [], f"QML-Warnungen/Fehler aufgetreten: {msgs}"
    finally:
        qInstallMessageHandler(prev)


def test_passwordless_toggle_uses_helper_and_real_state(qapp):
    from kernwacht.main import Backend
    from kernwacht.backend import privileged_helper as ph

    b = Backend()
    calls = []
    b._help.start = lambda sub, args=None: calls.append((sub, list(args or []))) or True
    assert b.setPasswordlessUpdates(True) is True
    assert calls[-1][0] == "configure-passwordless"
    assert calls[-1][1] == ["enable", ph.current_username()]
    assert b.setPasswordlessUpdates(False) is True
    assert calls[-1][1] == ["disable", ph.current_username()]
    # Property liest den echten Systemzustand, kein lokales Flag
    assert b.passwordlessEnabled == ph.passwordless_enabled()


def test_settings_defaults_dark_and_motion(tmp_path, monkeypatch):
    from kernwacht.backend import settings as st_mod
    monkeypatch.setattr(st_mod, "CONFIG_FILE", tmp_path / "config.json")
    svc = st_mod.SettingsService()
    assert svc.theme == "dark"
    assert svc.get("reduce_motion") is False
    assert svc.get("auto_check") is True
    assert svc.background_interval == "daily"


def test_find_reclaimable_processes_protects_critical_and_flags_hogs():
    from kernwacht.backend.resource_advisor import find_reclaimable_processes

    procs = [
        {"pid": 1, "name": "systemd", "cmd": "/sbin/systemd", "rss": 900 * 1024**2, "cpu": 0.0, "is_user": False, "zombie": False},
        {"pid": 200, "name": "plasmashell", "cmd": "/usr/bin/plasmashell", "rss": 900 * 1024**2, "cpu": 0.1, "is_user": True, "zombie": False},
        {"pid": 201, "name": "kwin_wayland", "cmd": "/usr/bin/kwin_wayland", "rss": 900 * 1024**2, "cpu": 0.1, "is_user": True, "zombie": False},
        {"pid": 300, "name": "big-idle-app", "cmd": "/usr/bin/big-idle-app", "rss": 600 * 1024**2, "cpu": 0.2, "is_user": True, "zombie": False},
        {"pid": 301, "name": "small-app", "cmd": "/usr/bin/small-app", "rss": 50 * 1024**2, "cpu": 0.2, "is_user": True, "zombie": False},
        {"pid": 302, "name": "cpu-hog", "cmd": "/usr/bin/cpu-hog", "rss": 80 * 1024**2, "cpu": 92.0, "is_user": True, "zombie": False},
        {"pid": 303, "name": "self-proc", "cmd": "python3", "rss": 500 * 1024**2, "cpu": 0.0, "is_user": True, "zombie": False},
    ]
    found = find_reclaimable_processes(procs, own_pid=303)
    pids = [p["pid"] for p in found]
    assert 300 in pids
    assert 302 in pids
    assert 1 not in pids
    assert 200 not in pids
    assert 201 not in pids
    assert 301 not in pids
    assert 303 not in pids


def test_process_groups_grouping():
    from kernwacht.backend.process_groups import (
        parse_cgroup, scope_to_app, group_processes,
    )

    # cgroup v2: App-Scope erkennen (letztes Pfad-Element, 0::-Zeile massgeblich)
    cg = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/app-org.gimp.GIMP-12345.scope"
    assert parse_cgroup(cg) == "app-org.gimp.GIMP-12345.scope"
    assert parse_cgroup("") == ""
    assert scope_to_app("app-org.gimp.GIMP-12345.scope") == "org.gimp.GIMP"
    assert scope_to_app("flatpak-org.videolan.VLC-7.scope") == "org.videolan.VLC"
    assert scope_to_app("user.slice") == ""
    assert scope_to_app("") == ""

    # Gruppierung: Scope → App, gleicher Executable → eine Gruppe, System → System-Bucket
    procs = [
        {"pid": 10, "name": "gimp", "cmd": "/usr/bin/gimp", "cpu": 5.0, "rss": 100 * 1024**2,
         "is_user": True, "cgroup_scope": "app-org.gimp.GIMP-12345.scope"},
        {"pid": 11, "name": "gimp", "cmd": "/usr/bin/gimp --new-instance", "cpu": 1.0, "rss": 50 * 1024**2,
         "is_user": True, "cgroup_scope": "app-org.gimp.GIMP-999.scope"},
        {"pid": 20, "name": "firefox", "cmd": "/usr/lib/firefox/firefox", "cpu": 2.0, "rss": 200 * 1024**2,
         "is_user": True, "cgroup_scope": ""},
        {"pid": 21, "name": "firefox", "cmd": "/usr/lib/firefox/firefox -contentproc", "cpu": 0.5, "rss": 80 * 1024**2,
         "is_user": True, "cgroup_scope": ""},
        {"pid": 1, "name": "systemd", "cmd": "/sbin/systemd", "cpu": 0.0, "rss": 10 * 1024**2,
         "is_user": False, "cgroup_scope": ""},
        {"pid": 2, "name": "kworker", "cmd": "kworker", "cpu": 0.0, "rss": 0,
         "is_user": False, "cgroup_scope": ""},
    ]
    groups = group_processes(procs, own_pid=999)
    by_id = {g["id"]: g for g in groups}

    # Beide GIMP-Scopes → eine App-Gruppe mit Aggregat-Werten
    gimp = by_id["app:org.gimp.GIMP"]
    assert gimp["kind"] == "app"
    assert gimp["count"] == 2
    assert gimp["rss"] == 150 * 1024**2
    assert abs(gimp["cpu"] - 6.0) < 0.01
    assert sorted(gimp["pids"]) == [10, 11]

    # Firefox-Prozesse (gleicher Executable) → eine exe-Gruppe
    ff = by_id["exe:firefox"]
    assert ff["kind"] == "app"
    assert ff["count"] == 2

    # Systemprozesse → ein geschützter System-Bucket, zuletzt sortiert
    sysg = by_id["system"]
    assert sysg["kind"] == "system"
    assert sysg["protected"] is True
    assert sysg["count"] == 2
    assert groups[-1]["id"] == "system"

    # Jeder Prozess kennt seine Gruppe (Basis für Detail-Ansicht)
    assert all("group" in p for p in procs)
    assert procs[0]["group"] == "app:org.gimp.GIMP"
    assert procs[4]["group"] == "system"


def test_process_groups_empty_and_no_raw_list():
    from kernwacht.backend.process_groups import group_processes

    # Leere Eingabe → keine Fehler, keine Gruppen
    assert group_processes([], own_pid=1) == []
    assert group_processes(None, own_pid=1) == []

    # Einzelner Nutzerprozess → genau eine App-Gruppe (nie eine Rohliste)
    groups = group_processes([
        {"pid": 5, "name": "kate", "cmd": "/usr/bin/kate", "cpu": 0.3, "rss": 40 * 1024**2,
         "is_user": True, "cgroup_scope": ""},
    ], own_pid=999)
    assert len(groups) == 1
    assert groups[0]["kind"] == "app"
    assert groups[0]["count"] == 1


def test_reclaim_processes_safety_and_batch_uninstall(qapp, monkeypatch, tmp_path):
    from kernwacht.main import Backend
    from kernwacht.backend.install_flow import InstallController

    b = Backend()
    killed = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: killed.append((pid, sig)))
    b.monitor._last_snapshot = {
        "procs": [
            {"pid": 2000, "name": "plasmashell", "cmd": "plasmashell", "rss": 500 * 1024**2, "cpu": 0.0, "is_user": True},
            {"pid": 2001, "name": "idle-app", "cmd": "/usr/bin/idle-app", "rss": 400 * 1024**2, "cpu": 0.0, "is_user": True},
        ]
    }
    res = b.reclaimProcesses([1, os.getpid(), 2000, 2001])
    assert res["closed"] == 1
    assert res["freed_bytes"] == 400 * 1024**2
    assert len(killed) == 1 and killed[0][0] == 2001

    # Batch preview & uninstall
    dp = tmp_path / "local-app.desktop"
    dp.write_text("[Desktop Entry]\nType=Application\nName=LocalApp\n", encoding="utf-8")
    batch = b.apps.uninstall_preview_batch([
        {"id": "sys", "name": "Systemd", "source": "Systempaket", "pkg": "systemd"},
        {"id": "loc", "name": "LocalApp", "source": "Lokal", "pkg": None, "desktop": str(dp)},
        {"id": "fp", "name": "Demo", "source": "Flatpak", "app_id": "org.demo.App", "scope": "user"},
    ])
    assert batch["removable_count"] == 2
    assert len(batch["blocked"]) == 1

    ctrl = InstallController()
    captured = []
    ctrl._start_with_kind = lambda steps, result_data=None, job_kind="updates": captured.append((steps, job_kind))
    ctrl.start_uninstall_batch(batch, True)
    assert len(captured) == 1
    steps, kind = captured[0]
    assert kind == "uninstall"
    assert ("flatpak_uninstall", {"id": "org.demo.App", "scope": "user"}) in steps
    assert ("flatpak_unused", None) in steps
    assert ("rm", [str(dp)]) in steps


def test_store_search_parsers_and_install_flow(qapp):
    from kernwacht.backend.app_manager import parse_flatpak_search, parse_dnf_search
    from kernwacht.backend.install_flow import InstallController

    fp_txt = (
        "org.videolan.VLC\tVLC\tVLC media player\t3.0.21\tfedora,flathub\n"
        "org.gimp.GIMP\tGIMP\tImage editor\t3.0.0\tflathub\n"
    )
    fp = parse_flatpak_search(fp_txt, {"org.gimp.GIMP"})
    assert len(fp) == 2
    assert fp[0]["remote"] == "flathub"
    assert fp[0]["installed"] is False
    assert fp[1]["installed"] is True

    dnf_txt = (
        "Paketquellen geladen.\n"
        "vlc-devel\tDev files\t3.0\tfedora\n"
        "vlc\tMedia player\t3.0\tfedora\n"
    )
    dnf = parse_dnf_search(dnf_txt, set(), query="vlc")
    assert [d["name"] for d in dnf] == ["vlc"]

    ctrl = InstallController()
    captured = []
    ctrl._start_with_kind = lambda steps, result_data=None, job_kind="updates": captured.append((steps, job_kind))
    ctrl.start_install_app("Flatpak", "org.videolan.VLC", "flathub")
    ctrl.start_install_app("Fedora", "vlc", "fedora")
    assert captured == [
        ([("flatpak_install", {"id": "org.videolan.VLC", "remote": "flathub"})], "app_install"),
        ([("dnf_install", ["vlc"])], "app_install"),
    ]


def test_apps_grid_is_scrollable_and_discover_renders(qapp):
    from PySide6.QtCore import QObject, qInstallMessageHandler
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtQml import QQmlApplicationEngine
    from kernwacht.main import Backend

    msgs: list[str] = []
    prev = qInstallMessageHandler(lambda t, c, m: msgs.append(f"{t.name}: {m}"))
    try:
        b = Backend()
        eng = QQmlApplicationEngine()
        qml_dir = SRC_DIR / "kernwacht" / "qml"
        eng.addImportPath(str(qml_dir))
        eng.rootContext().setContextProperty("backend", b)
        eng.load(str(qml_dir / "Main.qml"))
        root = eng.rootObjects()[0]
        root.setProperty("currentIndex", 1)
        # Fenster fest klein setzen: Nur dann ist garantiert, dass viele
        # Apps das Raster überlaufen (Bildschirmgrößen variieren je System).
        try:
            root.setWidth(720)
            root.setHeight(440)
        except Exception:  # noqa: BLE001 – Größen-API optional
            pass
        qapp.processEvents()

        # 60 Apps einspeisen und prüfen, dass GridView scrollen kann
        many = [{
            "id": f"app-{i}", "app_id": f"org.demo.App{i}", "name": f"App {i}",
            "comment": "Test", "version": "1.0", "source": "Flatpak", "scope": "user",
            "icon": "application-x-executable", "size_kb": 1024, "pkg": None,
            "desktop": None, "exec": f"org.demo.App{i}", "data_paths": [],
            "safety": "safe", "safety_reason": "Isolierte App – kann sicher entfernt werden.",
            "system_component": False,
        } for i in range(60)]
        b.apps.scanDone.emit({"apps": many, "counts": {"Flatpak": 60}})
        qapp.processEvents()

        # Das gefüllte Raster suchen: Es gibt mehrere Raster mit gleicher
        # Zellhöhe (Installierte Apps / Entdecken); auf langsamen Maschinen
        # braucht das Layout zudem ein paar Event-Runden, bis Höhe und
        # Inhalt stabil sind. Gesucht wird das Raster mit Inhalt > Viewport.
        grid = None
        for _ in range(50):
            qapp.processEvents()
            for cand in root.findChildren(QQuickItem):
                if (cand.property("cellHeight") == 94 and cand.height() > 0
                        and cand.property("contentHeight") > cand.height()):
                    grid = cand
                    break
            if grid is not None:
                break
        cands = [(c.property("cellHeight"), c.height(), c.property("contentHeight"))
                 for c in root.findChildren(QQuickItem) if c.property("cellHeight") == 94]
        assert grid is not None, f"kein gefülltes, scrollbares Raster gefunden: {cands}"
        # Exakt an die Scroll-Grenze setzen (Werte außerhalb schnappen
        # je nach Qt-Version wieder zurück – hier bleibt es stabil).
        max_y = grid.property("contentHeight") - grid.height()
        grid.setProperty("contentY", max_y)
        qapp.processEvents()
        if grid.property("contentY") == 0:
            grid.setProperty("contentY", max(1, int(max_y) // 2))
            qapp.processEvents()
        assert grid.property("contentY") > 0, "GridView konnte nicht gescrollt werden!"

        # Store-Ansicht + Suchergebnisse prüfen (Eltern mit mode-Property suchen)
        apps_view = grid.parentItem()
        while apps_view is not None and apps_view.property("mode") is None:
            apps_view = apps_view.parentItem()
        assert apps_view is not None
        apps_view.setProperty("mode", "discover")
        b.apps.searchDone.emit({"query": "vlc", "items": [{
            "id": "org.videolan.VLC", "app_id": "org.videolan.VLC",
            "name": "VLC", "desc": "Media Player", "version": "3.0.21",
            "source": "Flatpak", "remote": "flathub", "installed": False,
            "format_label": "Flatpak · Flathub", "recommended": True,
            "recommend_reason": "Empfohlen für Desktop-Apps: aktuelle Version & isolierte Sandbox.",
            "hint": "",
        }, {
            "id": "rpm:vlc", "app_id": "vlc",
            "name": "vlc", "desc": "Media Player RPM", "version": "3.0.21",
            "source": "Fedora", "remote": "rpmfusion-free", "installed": False,
            "format_label": "RPM Fusion (Nativ)", "recommended": False,
            "recommend_reason": "", "hint": "Native Alternative aus RPM Fusion mit Multimedia-Codecs.",
        }]})
        qapp.processEvents()
        assert msgs == [], f"QML-Warnungen/Fehler: {msgs}"
    finally:
        qInstallMessageHandler(prev)


def test_classify_app_safety_and_recommend_store_items():
    from kernwacht.backend.app_manager import classify_app_safety, recommend_store_items

    # Kritische Desktop-/Systempakete & Kernwacht selbst -> critical (rot)
    for app in (
        {"name": "Emoji Selector", "source": "Systempaket", "pkg": "plasma-desktop"},
        {"name": "Dolphin", "source": "Systempaket", "pkg": "dolphin"},
        {"name": "Konsole", "source": "Systempaket", "pkg": "konsole"},
        {"name": "Systemd", "source": "Systempaket", "pkg": "systemd"},
        {"name": "Kernwacht", "source": "Lokal", "desktop": "/home/u/.local/share/applications/kernwacht.desktop", "exec": "kernwacht"},
    ):
        safety, reason = classify_app_safety(app)
        assert safety == "critical", f"Erwartet critical für {app}: got {safety} ({reason})"
        assert reason

    # Normale Benutzer-Apps -> safe (grün)
    for app in (
        {"name": "Spotify", "source": "Flatpak", "pkg": None},
        {"name": "Brave Web Browser", "source": "Systempaket", "pkg": "brave-browser"},
        {"name": "Gwenview", "source": "Systempaket", "pkg": "gwenview"},
        {"name": "Steam", "source": "Systempaket", "pkg": "steam"},
        {"name": "DemoApp", "source": "Lokal", "desktop": "/home/u/.local/share/applications/demoapp.desktop"},
    ):
        safety, reason = classify_app_safety(app)
        assert safety == "safe", f"Erwartet safe für {app}: got {safety} ({reason})"
        assert reason

    # Desktop-App: Flathub gewinnt gegen Fedora-Flatpak und RPM
    vlc_ranked = recommend_store_items([
        {"id": "1", "app_id": "vlc", "name": "vlc", "desc": "VLC", "source": "Fedora", "remote": "fedora", "installed": False},
        {"id": "2", "app_id": "org.videolan.VLC", "name": "VLC", "desc": "VLC", "source": "Flatpak", "remote": "fedora", "installed": False},
        {"id": "3", "app_id": "org.videolan.VLC", "name": "VLC", "desc": "VLC", "source": "Flatpak", "remote": "flathub", "installed": False},
    ], "vlc")
    assert vlc_ranked[0]["remote"] == "flathub"
    assert vlc_ranked[0]["recommended"] is True
    assert "Flathub" in vlc_ranked[0]["format_label"]
    assert vlc_ranked[1]["recommended"] is False

    # System-/CLI-/Treiber-Paket: Nativ (RPM Fusion / Fedora) gewinnt gegen Flatpak
    ffmpeg_ranked = recommend_store_items([
        {"id": "1", "app_id": "org.ffmpeg.FFmpeg", "name": "FFmpeg", "desc": "Tool", "source": "Flatpak", "remote": "flathub", "installed": False},
        {"id": "2", "app_id": "ffmpeg", "name": "ffmpeg", "desc": "Audio/Video", "source": "Fedora", "remote": "rpmfusion-free", "installed": False},
    ], "ffmpeg")
    assert ffmpeg_ranked[0]["source"] == "Fedora"
    assert ffmpeg_ranked[0]["recommended"] is True
    assert "RPM Fusion" in ffmpeg_ranked[0]["format_label"]
