"""Tests für Smart Insights, Autostart-Toggles und Cleaner-Helfer."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from kernwacht.backend import resource_advisor as ra
from kernwacht.backend import autostart as autos
from kernwacht.backend.cleaner import dir_size


def _snap(**over):
    base = {
        "cpu": {"percent": 12.0, "temp": 55.0, "history": [10, 12, 11]},
        "mem": {"percent": 40.0, "swap_used_kb": 0, "swap_total_kb": 8388608},
        "gpu": [],
        "disks": [{"mount": "/", "percent": 55.0, "free": 100 * 1024**3}],
    }
    base.update(over)
    return base


def test_no_insights_when_optimal():
    assert ra.analyze(_snap(), [], [10, 12, 11]) == []


def test_cpu_hog_detected():
    procs = [{"pid": 1, "name": "miner", "cpu": 95.0, "rss": 1024, "zombie": False}]
    out = ra.analyze(_snap(), procs, [90, 92, 95])
    assert any(i["id"] == "cpu-hog" for i in out)
    hog = next(i for i in out if i["id"] == "cpu-hog")
    assert hog["actions"][0]["payload"] == [1]


def test_mem_pressure_names_top_consumer():
    procs = [
        {"pid": 1, "name": "big1", "cpu": 1.0, "rss": 8 * 1024**3, "zombie": False},
        {"pid": 2, "name": "big2", "cpu": 1.0, "rss": 6 * 1024**3, "zombie": False},
        {"pid": 3, "name": "big3", "cpu": 1.0, "rss": 4 * 1024**3, "zombie": False},
        {"pid": 4, "name": "small", "cpu": 1.0, "rss": 1024, "zombie": False},
    ]
    out = ra.analyze(_snap(mem={"percent": 91.0, "swap_used_kb": 0, "swap_total_kb": 0}), procs)
    mem = next(i for i in out if i["id"] == "mem-pressure")
    # Alltagssprache: größter Verbraucher wird namentlich genannt (nur einer)
    assert "big1" in mem["text"]
    assert "ungewöhnlich viel Arbeitsspeicher" in mem["text"]
    assert "small" not in mem["text"] and "big2" not in mem["text"]


def test_disk_low():
    out = ra.analyze(_snap(disks=[{"mount": "/home", "percent": 92.0, "free": 5 * 1024**3}]), [])
    assert any(i["id"] == "disk-/home" for i in out)


def test_thermal():
    out = ra.analyze(_snap(cpu={"percent": 50.0, "temp": 91.0, "history": [50]}), [])
    assert any(i["id"] == "thermal-cpu" for i in out)


def test_zombies():
    procs = [{"pid": i, "name": "z", "cpu": 0.0, "rss": 0, "zombie": True} for i in range(5)]
    out = ra.analyze(_snap(), procs, [5, 5, 5])
    assert any(i["id"] == "zombies" for i in out)


# ------------------------------------------------------------- Autostart --

def test_safe_filename():
    assert autos.safe_filename("kdeconnect") == "kdeconnect.desktop"
    assert " " not in autos.safe_filename("kde connect!")
    assert "/" not in autos.safe_filename("a/b")


def test_autostart_toggle_writes_user_override(tmp_path, monkeypatch):
    # Isolierte Verzeichnisse – niemals das echte Home-Anzeige-Verzeichnis anfassen
    user_dir = tmp_path / "user-autostart"
    sys_dir = tmp_path / "sys-autostart"
    user_dir.mkdir()
    sys_dir.mkdir()
    monkeypatch.setattr(autos, "USER_AUTOSTART", user_dir)
    monkeypatch.setattr(autos, "SYSTEM_AUTOSTART", sys_dir)

    sys_file = sys_dir / "example.desktop"
    sys_file.write_text(
        "[Desktop Entry]\nType=Application\nName=Beispiel\nIcon=beispiel-icon\nExec=/usr/bin/beispiel\n",
        encoding="utf-8")

    svc = autos.AutostartService()
    entries = svc.list()
    assert len(entries) == 1
    assert entries[0]["enabled"] is True
    assert entries[0]["is_user"] is False

    # Ausschalten → User-Override entsteht, Systemdatei bleibt intakt, Icon bleibt erhalten
    assert svc.set_enabled(entries[0], False)
    assert sys_file.read_text(encoding="utf-8").count("Hidden") == 0  # unverändert
    overrides = list(user_dir.glob("*.desktop"))
    assert len(overrides) == 1
    content = overrides[0].read_text(encoding="utf-8")
    assert "X-GNOME-Autostart-enabled=false" in content
    assert "Icon=beispiel-icon" in content

    entries2 = svc.list()
    assert entries2[0]["enabled"] is False
    assert entries2[0]["icon"] == "beispiel-icon"

    # Wieder einschalten
    assert svc.set_enabled(entries2[0], True)
    entries3 = svc.list()
    assert entries3[0]["enabled"] is True


def test_autostart_user_file_with_spaces_updates_in_place(tmp_path, monkeypatch):
    user_dir = tmp_path / "user-autostart"
    sys_dir = tmp_path / "sys-autostart"
    user_dir.mkdir()
    sys_dir.mkdir()
    monkeypatch.setattr(autos, "USER_AUTOSTART", user_dir)
    monkeypatch.setattr(autos, "SYSTEM_AUTOSTART", sys_dir)

    ufile = user_dir / "My App.desktop"
    ufile.write_text("[Desktop Entry]\nType=Application\nName=My App\nExec=/bin/true\n", encoding="utf-8")

    svc = autos.AutostartService()
    entries = svc.list()
    assert svc.set_enabled(entries[0], False)
    assert len(list(user_dir.glob("*.desktop"))) == 1
    assert "X-GNOME-Autostart-enabled=false" in ufile.read_text(encoding="utf-8")


# --------------------------------------------------------------- Cleaner --

def test_dir_size(tmp_path):
    (tmp_path / "a").write_bytes(b"x" * 1000)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b").write_bytes(b"y" * 500)
    assert dir_size(tmp_path) == 1500


def test_dir_size_missing(tmp_path):
    assert dir_size(tmp_path / "gibtsnicht") == 0