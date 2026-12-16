"""Tests für eigenständige Apps (Antigravity, Electron-Apps, llama.cpp)
sowie für die parallele Prüfung aller Update-Quellen."""
import io
import json
import os
import struct
import sys
import tarfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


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


def _make_asar(path: Path, version: str, name: str = "demo") -> Path:
    pkg = json.dumps({"name": name, "version": version}).encode("utf-8")
    header_obj = {"files": {"package.json": {"size": len(pkg), "offset": 0}}}
    header = json.dumps(header_obj).encode("utf-8")
    json_size = len(header)
    data_start = 16 + json_size
    pickle_size = data_start - 8
    head = struct.pack("<IIII", 4, pickle_size, pickle_size - 4, json_size)
    path.write_bytes(head + header + pkg)
    return path


def _make_antigravity_tar(path: Path, *, with_evil: bool = False,
                          with_asar: bool = True) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        def add(name: str, data: bytes):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))

        add("Antigravity-x64/antigravity", b"#!/bin/sh\necho neu\n")
        if with_asar:
            add("Antigravity-x64/resources/app.asar", b"fake-asar")
        if with_evil:
            add("../evil.txt", b"boese")
            add("/tmp/abs-evil.txt", b"boese")
    return path


# --------------------------------------------------------- Antigravity --

def test_parse_antigravity_download_page():
    from kernwacht.backend.standalone import parse_antigravity_download_page

    html = ('<a href="https://storage.googleapis.com/antigravity-public/'
            'antigravity-hub/2.41.1-6030960702128128/linux-x64/Antigravity.tar.gz">x</a>'
            '<a href="https://storage.googleapis.com/antigravity-public/'
            'antigravity-hub/2.41.1-6030960702128128/linux-arm/Antigravity.tar.gz">y</a>')
    rel = parse_antigravity_download_page(html, "x64")
    assert rel["build"] == "2.41.1-6030960702128128"
    assert rel["version"] == "2.41.1"
    assert rel["url"].endswith("/linux-x64/Antigravity.tar.gz")
    rel_arm = parse_antigravity_download_page(html, "arm")
    assert rel_arm["url"].endswith("/linux-arm/Antigravity.tar.gz")
    assert parse_antigravity_download_page("kein link", "x64") is None


def test_antigravity_validators_reject_evil():
    from kernwacht.backend.standalone import (
        valid_antigravity_build, valid_antigravity_target, valid_antigravity_url)

    good_url = ("https://storage.googleapis.com/antigravity-public/antigravity-hub/"
                "2.41.1-123/linux-x64/Antigravity.tar.gz")
    assert valid_antigravity_url(good_url)
    assert not valid_antigravity_url("https://evil.example/Antigravity.tar.gz")
    assert not valid_antigravity_url(good_url + "; rm -rf /")
    assert not valid_antigravity_url(good_url.replace("https://", "http://"))
    assert valid_antigravity_build("2.41.1-6030960702128128")
    assert not valid_antigravity_build("../../etc/passwd")
    assert not valid_antigravity_build("a;id")
    assert valid_antigravity_target("/opt/antigravity")
    assert not valid_antigravity_target("/opt/antigravity/../evil")
    assert not valid_antigravity_target("/etc")


def test_version_comparison():
    from kernwacht.backend.standalone import is_newer_version, version_key

    assert is_newer_version("1.12.7", "1.12.5")
    assert is_newer_version("v2.0", "1.99.9")
    assert not is_newer_version("1.12.5", "1.12.7")
    assert not is_newer_version("", "1.0")
    assert version_key("2.41.1") > version_key("2.40.0")


def test_parse_app_update_yml_and_asar(tmp_path):
    from kernwacht.backend.standalone import parse_app_update_yml, read_asar_package_json

    cfg = parse_app_update_yml(
        "owner: OpenWhispr\nrepo: openwhispr\nprovider: github\n"
        "private: false\n# Kommentar\nkaputt-ohne-doppelpunkt\n")
    assert cfg["owner"] == "OpenWhispr"
    assert cfg["provider"] == "github"

    asar = _make_asar(tmp_path / "app.asar", "1.12.5", "open-whispr")
    pkg = read_asar_package_json(asar)
    assert pkg["version"] == "1.12.5"
    assert pkg["name"] == "open-whispr"
    assert read_asar_package_json(tmp_path / "fehlt.asar") == {}


def test_safe_extract_tar_rejects_escape(tmp_path):
    from kernwacht.backend.standalone import safe_extract_tar

    evil = _make_antigravity_tar(tmp_path / "evil.tar.gz", with_evil=True)
    with pytest.raises(ValueError):
        safe_extract_tar(evil, tmp_path / "out")
    assert not (tmp_path / "evil.txt").exists()

    good = _make_antigravity_tar(tmp_path / "good.tar.gz")
    root = safe_extract_tar(good, tmp_path / "out2")
    assert root.name == "Antigravity-x64"
    assert (root / "antigravity").is_file()


def test_install_antigravity_archive_and_rollback(tmp_path):
    from kernwacht.backend.standalone import install_antigravity_archive

    target = tmp_path / "antigravity"
    target.mkdir()
    (target / "antigravity").write_text("alt")
    (target / "resources").mkdir()
    (target / "resources" / "app.asar").write_bytes(b"alt-asar")
    (target / ".installed_build").write_text("2.40.0-alt\n")

    archive = _make_antigravity_tar(tmp_path / "new.tar.gz")
    install_antigravity_archive(archive, "2.41.1-6030960702128128", target)
    assert (target / ".installed_build").read_text(encoding="utf-8").strip() == \
        "2.41.1-6030960702128128"
    assert (target / "antigravity").read_text(encoding="utf-8").startswith("#!")
    assert (target / "resources" / "app.asar").read_bytes() == b"fake-asar"

    # Kaputtes Archiv: alte Installation bleibt unverändert (Rückrolle)
    broken = _make_antigravity_tar(tmp_path / "broken.tar.gz", with_asar=False)
    with pytest.raises(ValueError):
        install_antigravity_archive(broken, "2.42.0-1", target)
    assert (target / ".installed_build").read_text(encoding="utf-8").strip() == \
        "2.41.1-6030960702128128"
    assert (target / "antigravity").read_text(encoding="utf-8").startswith("#!")


# ------------------------------------------------------------ Erkennung --

def test_check_standalone_detects_antigravity_and_github_app(qapp, tmp_path, monkeypatch):
    from kernwacht.backend import updater as upd
    from kernwacht.backend.updater import UpdaterService

    monkeypatch.setattr(upd, "find_antigravity_install", lambda: tmp_path)
    monkeypatch.setattr(upd, "read_antigravity_installed",
                        lambda p: ("2.40.0", "2.40.0-alt"))
    monkeypatch.setattr(upd, "fetch_antigravity_release", lambda arch=None: {
        "url": ("https://storage.googleapis.com/antigravity-public/antigravity-hub/"
                "2.41.1-6030960702128128/linux-x64/Antigravity.tar.gz"),
        "build": "2.41.1-6030960702128128",
        "version": "2.41.1",
    })
    monkeypatch.setattr(upd, "discover_app_update_configs", lambda roots=None: [{
        "app_dir": str(tmp_path / "OpenWhispr"),
        "name": "OpenWhispr",
        "package_name": "open-whispr",
        "version": "1.12.5",
        "provider": "github",
        "owner": "OpenWhispr",
        "repo": "openwhispr",
        "url": "",
        "desktop": "",
        "desktop_icon": "open-whispr",
    }])
    monkeypatch.setattr(upd, "fetch_github_latest",
                        lambda owner, repo: {"version": "1.12.7",
                                             "url": "https://github.com/OpenWhispr/openwhispr/releases/tag/v1.12.7"})

    svc = UpdaterService()
    svc._llama_update_item = lambda: None
    items, errors = svc._check_standalone()
    by_name = {it["name"]: it for it in items}
    assert by_name["Google Antigravity"]["current"] == "2.40.0"
    assert by_name["Google Antigravity"]["version"] == "2.41.1"
    assert by_name["Google Antigravity"]["manual"] is False
    assert by_name["OpenWhispr"]["version"] == "1.12.7"
    assert by_name["OpenWhispr"]["manual"] is True
    assert by_name["OpenWhispr"]["hint"]
    assert errors == []


def test_install_plan_standalone_only_valid_antigravity():
    from kernwacht.backend.updater import UpdaterService

    svc = UpdaterService.__new__(UpdaterService)
    good_url = ("https://storage.googleapis.com/antigravity-public/antigravity-hub/"
                "2.41.1-6030960702128128/linux-x64/Antigravity.tar.gz")
    result = {"standalone": [
        {"id": "standalone:antigravity", "name": "Google Antigravity",
         "app": "antigravity", "manual": False, "url": good_url,
         "build": "2.41.1-6030960702128128", "dir": "/opt/antigravity"},
        {"id": "standalone:evil", "name": "Böse", "app": "antigravity",
         "manual": False, "url": "https://evil.example/x.tar.gz; rm -rf /",
         "build": "1-2", "dir": "/opt/antigravity"},
        {"id": "standalone:openwhispr", "name": "OpenWhispr", "app": "open-whispr",
         "manual": True, "url": "https://github.com/x/y", "build": "1", "dir": "/opt/OpenWhispr"},
    ]}
    plan = svc.install_plan(result, {"standalone": True})
    assert plan["steps"] == [
        ("standalone_update_one", {
            "app": "antigravity", "url": good_url,
            "build": "2.41.1-6030960702128128", "dir": "/opt/antigravity",
            "name": "Google Antigravity",
        }),
    ]
    # Nur bekannte IDs; manuelle Apps nie automatisch
    plan2 = svc.install_plan(result, {"standalone": ["unbekannt", "standalone:openwhispr"]})
    assert plan2["steps"] == []


def test_install_controller_standalone_step_validation(qapp, monkeypatch):
    from kernwacht.backend import install_flow as flow
    from kernwacht.backend.install_flow import InstallController

    good_url = ("https://storage.googleapis.com/antigravity-public/antigravity-hub/"
                "2.41.1-6030960702128128/linux-x64/Antigravity.tar.gz")
    ctrl = InstallController()
    assert ctrl._standalone_script() is not None
    started = []

    def fake_start(exe, args, label):
        started.append((exe, args, label))
        return True

    ctrl._runner.start = fake_start
    ctrl._busy = True
    ctrl._queue = [
        ("standalone_update_one", {"app": "antigravity", "url": "https://evil.example/x",
                                   "build": "1-2", "dir": "/opt/antigravity",
                                   "name": "Böse"}),
        ("standalone_update_one", {"app": "antigravity", "url": good_url,
                                   "build": "2.41.1-6030960702128128",
                                   "dir": "/opt/antigravity", "name": "Google Antigravity"}),
    ]
    ctrl._results = {"ok": 0, "failed": [], "kind": "updates"}
    ctrl._runner_kind = ""
    ctrl._next()
    # Böse URL: als Fehlschlag gezählt und übersprungen; danach startet der
    # gültige Schritt das Standalone-Skript ohne Shell (genau ein Prozess).
    assert ctrl._results["failed"] == ["standalone_update_one"]
    assert len(started) == 1
    exe, args, label = started[0]
    assert exe and "python" in exe
    assert Path(args[0]).name == "kernwacht-standalone-update.py"
    assert args[1:] == ["--app", "antigravity", "--url", good_url,
                        "--build", "2.41.1-6030960702128128", "--dir", "/opt/antigravity"]
    ctrl._on_runner_done(0, label)
    assert ctrl._results["ok"] == 1
    assert ctrl.busy is False


# ---------------------------------------------------------- Parallelität --

def test_check_all_runs_sources_in_parallel(qapp, monkeypatch):
    from kernwacht.backend import updater as upd
    from kernwacht.backend.updater import UpdaterService

    monkeypatch.setattr(upd, "save_json", lambda *a, **k: None)
    svc = UpdaterService()
    calls = []

    def slow(key, value):
        def _fn(*a, **k):
            time.sleep(0.35)
            calls.append(key)
            return value
        return _fn

    svc._check_dnf = slow("dnf", ([{"name": "a"}], False))
    svc._check_flatpak = slow("flatpak", ([{"name": "b"}], False))
    svc._check_flatpak_runtimes = slow("runtime", ([], False))
    svc._check_firmware = slow("firmware", [])
    svc._check_tools = slow("tools", ([{"name": "cargo-audit"}], [], []))
    svc._check_standalone = slow("standalone", ([
        {"id": "standalone:antigravity", "manual": False},
        {"id": "standalone:manual", "manual": True},
    ], []))
    svc._check_appimages = slow("appimages", [])
    svc._enrich_dnf_items = lambda items: None
    svc._enrich_flatpak_items = lambda items: None
    svc._enrich_flatpak_runtime_items = lambda items: None
    svc.needs_reboot = lambda: False

    start = time.time()
    result = svc._check_all(force=False)
    elapsed = time.time() - start
    # 7 Quellen à 0,35 s: seriell wären es > 2,4 s, parallel etwa 0,4 s
    assert elapsed < 1.5, f"zu langsam ({elapsed:.2f} s) – Quellen laufen nicht parallel"
    assert set(calls) == {"dnf", "flatpak", "runtime", "firmware", "tools",
                          "standalone", "appimages"}
    # Manuelle eigenständige Apps zählen nicht zur Update-Gesamtzahl
    assert result["total"] == 1 + 1 + 1 + 1
    assert len(result["standalone"]) == 2
    assert result["errors"] == []


def test_crate_version_cache(qapp, monkeypatch):
    from kernwacht.backend import updater as upd
    from kernwacht.backend.updater import UpdaterService

    upd._CRATE_CACHE.clear()
    upd._CRATE_CACHE["cargo-audit"] = (time.time(), "0.23.0")

    def boom(*a, **k):
        raise AssertionError("Netzwerk darf bei frischem Cache nicht genutzt werden")

    monkeypatch.setattr(upd.urllib.request, "urlopen", boom)
    svc = UpdaterService()
    assert svc._crate_latest_version("cargo-audit") == "0.23.0"
    assert svc._crate_latest_version("böse;rm") == ""
    upd._CRATE_CACHE.pop("cargo-audit", None)
