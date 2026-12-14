"""Tests für die Parser und Klassifikations-Logik (reine Funktionen)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from kernwacht.backend.monitor import (
    parse_meminfo, parse_cpu_line, cpu_percent, parse_net_dev,
    parse_diskstats, parse_process_stat, statm_rss_bytes,
)
from kernwacht.backend.updater import (
    parse_dnf5_check_upgrade, parse_dnf5_json, parse_flatpak_list, parse_fwupd_json,
    categorize_packages, kernel_reboot_needed, UpdaterService,
)
from kernwacht.backend.util import run as util_run, translate_error
from kernwacht.backend.app_manager import protected_hit, parse_desktop_file
from kernwacht.backend.cleaner import parse_journal_size
from kernwacht.backend.history import parse_dnf5_history


# --------------------------------------------------------------- Monitor --

def test_parse_meminfo():
    text = (
        "MemTotal:       32635680 kB\n"
        "MemFree:          310000 kB\n"
        "MemAvailable:   17000000 kB\n"
        "Buffers:          500000 kB\n"
        "Cached:         17000000 kB\n"
        "SwapTotal:       8388608 kB\n"
        "SwapFree:        6800000 kB\n"
    )
    m = parse_meminfo(text)
    assert m["mem_total_kb"] == 32635680
    assert m["mem_available_kb"] == 17000000
    assert m["swap_total_kb"] == 8388608


def test_cpu_percent():
    prev = parse_cpu_line("cpu 100 0 50 800 20 0 0 0 0 0")
    cur = parse_cpu_line("cpu 110 0 55 825 22 0 0 0 0 0")
    # total: 970 -> 1012 (+42), idle+iowait: 820 -> 847 (+27), busy: +15
    pct = cpu_percent(prev, cur)
    assert abs(pct - (15 / 42 * 100)) < 0.01


def test_cpu_percent_zero_division():
    z = parse_cpu_line("cpu 0 0 0 0 0 0 0 0 0 0")
    assert cpu_percent(z, z) == 0.0


def test_parse_net_dev():
    text = (
        "Inter-|   Receive|  Transmit\n"
        " face |bytes packets errs drop fifo frame compressed multicast|bytes packets\n"
        "    lo: 1000 10 0 0 0 0 0 0 2000 10 0 0 0 0 0 0\n"
        "  wlan0: 500000 400 0 0 0 0 0 0 60000 300 0 0 0 0 0 0\n"
        "eth0: 100000 100 0 0 0 0 0 0 20000 50 0 0 0 0 0 0\n"
    )
    d = parse_net_dev(text)
    assert "lo" not in d
    assert d["wlan0"] == (500000, 60000)


def test_parse_diskstats():
    text = (
        " 11   0 nvme0n1 100 0 9000 50 0 0 100 60 0 0 0 0 0 0\n"
        " 11   1 nvme0n1p1 50 0 4000 20 0 0 50 30 0 0 0 0 0 0\n"
        "   8   0 sda 10 0 200 5 0 0 10 6 0 0 0 0 0 0\n"
    )
    d = parse_diskstats(text)
    assert "nvme0n1p1" not in d          # Partition muss raus
    assert d["nvme0n1"] == (9000, 100)  # sectors read / written
    assert d["sda"] == (200, 10)


def test_parse_process_stat():
    raw = ("1234 (kwin_wayland) S 1 1234 0 0 -1 1077936128 5000 0 0 5 3 0 0 "
           "20 0 8 0 999 123456789 5000 18446744073709551615 0 0")
    st = parse_process_stat(raw)
    assert st["comm"] == "kwin_wayland"
    assert st["state"] == "S"
    assert st["utime"] == 5
    assert st["stime"] == 3
    assert st["priority"] == 20
    assert st["nice"] == 0


def test_parse_process_stat_paren_name():
    raw = "9 (weird (name)) S 1 0 0 0 -1 0 0 0 0 1 1 0 0 0 0 0 0 0 0 0"
    st = parse_process_stat(raw)
    assert st is not None
    assert st["comm"] == "weird (name)"


def test_statm_rss():
    assert statm_rss_bytes("12345 64 100 100 100 0 0", 4) == 64 * 4


# --------------------------------------------------------------- Updater --

def test_parse_dnf5_check_upgrade_german():
    out = (
        "Paketquellen aktualisieren und laden:\n"
        " Fedora 45 - x86_64  55% | 1.2 MiB/s | 3.4 MiB | 00:00:01\n"
        "Paketquellen geladen.\n"
        "\n"
        "firefox.x86_64 135.0-1.fc45 updates\n"
        "kernel.x86_64 6.18.9-200.fc45 updates\n"
        "python3-libs.x86_64 3.15.2-1.fc45 updates\n"
    )
    items = parse_dnf5_check_upgrade(out)
    names = [i["name"] for i in items]
    assert "firefox.x86_64" in names
    assert "kernel.x86_64" in names
    assert "python3-libs.x86_64" in names
    # Kopfzeilen dürfen nicht als Pakete durchgehen
    assert not any("Fedora" in n for n in names)
    assert not any("MiB" in n for n in names)


def test_parse_dnf5_check_upgrade_repos_not_skipped():
    out = (
        "Paketquellen aktualisieren und laden:\n"
        " Fedora 45 - x86_64  100% | 249.1 KiB/s | 7.7 KiB | 00m00s\n"
        "Paketquellen geladen.\n"
        "google-chrome-stable.x86_64 135.0.0-1 google-chrome\n"
        "ffmpeg-libs.x86_64 7.1-2.fc45 rpmfusion-free-updates\n"
    )
    items = parse_dnf5_check_upgrade(out)
    names = [i["name"] for i in items]
    assert names == ["google-chrome-stable.x86_64", "ffmpeg-libs.x86_64"]


def test_parse_flatpak_list():
    # Spaltenreihenfolge: application, name, version, origin (wie --columns=...)
    out = ("org.mozilla.firefox\tFirefox\t135.0\tflathub\n"
           "org.gimp.GIMP\tGIMP\t3.0.0\tflathub\n")
    items = parse_flatpak_list(out)
    assert len(items) == 2
    assert items[0]["app_id"] == "org.mozilla.firefox"
    assert items[0]["name"] == "Firefox"
    assert items[0]["origin"] == "flathub"
    assert items[0]["size"] == ""
    assert items[1]["name"] == "GIMP"


def test_parse_flatpak_list_5cols():
    out = "com.spotify.Client\tSpotify\t1.2.95\t14,1\xa0MB\tflathub\n"
    items = parse_flatpak_list(out)
    assert len(items) == 1
    assert items[0]["app_id"] == "com.spotify.Client"
    assert items[0]["name"] == "Spotify"
    assert items[0]["size"] == "14,1\xa0MB"
    assert items[0]["origin"] == "flathub"


def test_parse_fwupd_json():
    assert parse_fwupd_json('{"Devices": []}') == []
    sample = '{"Devices": [{"Name": "System Firmware", "Version": "1.0", "Id": "fw1", "Releases": [{"Version": "1.1"}]}]}'
    res = parse_fwupd_json(sample)
    assert res == [{"name": "System Firmware", "current": "1.0", "release": "1.1", "id": "fw1"}]


def test_parse_dnf5_json_shapes():
    # Leeres Objekt = keine Updates (echtes dnf5-Verhalten ohne Treffer)
    assert parse_dnf5_json("{}") == []
    # upgrades-Liste mit getrennten Feldern
    txt = '{"upgrades": [{"name": "firefox", "arch": "x86_64", "epoch": 0, "version": "136.0", "release": "1.fc45", "repo": "updates"}]}'
    items = parse_dnf5_json(txt)
    assert items == [{"name": "firefox.x86_64", "version": "136.0-1.fc45", "repo": "updates"}]
    # Name trägt Architektur schon → nicht doppelt anhängen
    txt2 = '{"upgrades": [{"name": "vlc.x86_64", "arch": "x86_64", "version": "3.0", "release": "5.fc45"}]}'
    assert parse_dnf5_json(txt2)[0]["name"] == "vlc.x86_64"
    # Reine Liste + evr-Feld
    txt3 = '[{"name": "gimp", "arch": "x86_64", "evr": "2.10-3.fc45"}]'
    assert parse_dnf5_json(txt3) == [{"name": "gimp.x86_64", "version": "2.10-3.fc45"}]
    # Unbekanntes Format → None (Text-Fallback greift)
    assert parse_dnf5_json("kein json") is None
    assert parse_dnf5_json('{"sonstwas": 1}') is None


def test_kernel_reboot_needed():
    assert kernel_reboot_needed("6.17.1-300.fc45", ["6.18.9-200.fc45"]) is True
    assert kernel_reboot_needed("6.18.9-200.fc45", ["6.18.9-200.fc45"]) is False
    assert kernel_reboot_needed("6.18.9-200.fc45", ["6.17.1-1.fc45"]) is False
    assert kernel_reboot_needed("", ["6.18.9-200.fc45"]) is False
    assert kernel_reboot_needed("6.18.9-200.fc45", []) is False


def test_translate_error_friendly_german():
    assert "Passwort" in translate_error("pkexec cancelled", 126)
    assert "Internetverbindung" in translate_error("Name or service not known")
    assert "zu lange gedauert" in translate_error("timeout after 300s")
    assert "anderer Vorgang" in translate_error("Another process is running", 1)
    generic = translate_error("Segmentation fault (core dumped)")
    assert "Traceback" not in generic and "Segmentation" not in generic


def test_run_uses_c_locale():
    r = util_run(["/usr/bin/python3", "-c", "import os; print(os.environ.get('LC_ALL'))"], timeout=20)
    assert r.returncode == 0
    assert r.stdout.strip() == "C.UTF-8"
    # Fehlendes Programm → 127 statt Ausnahme
    r2 = util_run(["/gibt-es-nicht-xyz"], timeout=10)
    assert r2.returncode == 127


def test_install_plan_is_selective_per_app_and_firmware():
    svc = UpdaterService.__new__(UpdaterService)
    result = {
        "dnf": [{"name": "firefox.x86_64"}, {"name": "openssl.x86_64"}],
        "flatpak": [
            {"app_id": "org.mozilla.firefox", "scope": "user"},
            {"app_id": "org.gimp.GIMP", "scope": "user"},
            {"app_id": "org.videolan.VLC", "scope": "system"},
        ],
        "firmware": [{"id": "fw1"}, {"id": "fw2"}],
    }
    plan = svc.install_plan(result, {
        "dnf": ["firefox.x86_64"],
        "flatpak_user": ["org.mozilla.firefox"],
        "flatpak_system": [],
        "firmware": ["fw1"],
    })
    assert plan["steps"] == [
        ("dnf", ["firefox.x86_64"]),
        ("flatpak_user_one", {"id": "org.mozilla.firefox", "scope": "user"}),
        ("firmware_one", {"id": "fw1"}),
    ]
    # True = alle Einträge der Quelle, aber weiterhin einzeln pro App
    plan_all = svc.install_plan(result, {"flatpak_user": True, "firmware": True})
    kinds = [s[0] for s in plan_all["steps"]]
    assert kinds == ["flatpak_user_one", "flatpak_user_one", "firmware_one", "firmware_one"]


def test_categorize_packages():
    groups = categorize_packages(
        ["kernel", "kernel-core", "plasma-desktop", "qt6-qtbase",
         "openssl", "firefox", "gimp", "coolgame"])
    assert "kernel" in groups["kernel"]
    assert "plasma-desktop" in groups["desktop"]
    assert "openssl" in groups["security"] or "firefox" in groups["security"]
    assert "gimp" in groups["system"]


def test_protected_packages():
    assert protected_hit("kernel") is not None
    assert protected_hit("kernel-core") is not None
    assert protected_hit("glibc") is not None
    assert protected_hit("plasma-desktop") is not None
    assert protected_hit("dnf5") is not None
    assert protected_hit("gimp") is None
    assert protected_hit("firefox") is None
    assert protected_hit(None) is None


def test_parse_desktop_file(tmp_path):
    f = tmp_path / "test.desktop"
    f.write_text(
        "[Desktop Entry]\nType=Application\nName=Test\nComment=Ein Test\n"
        "Exec=/usr/bin/test --flag %U\nIcon=test\n",
        encoding="utf-8")
    info = parse_desktop_file(f)
    assert info["name"] == "Test"
    assert info["icon"] == "test"

    f2 = tmp_path / "hidden.desktop"
    f2.write_text(
        "[Desktop Entry]\nType=Application\nName=Versteckt\nNoDisplay=true\nExec=x\n",
        encoding="utf-8")
    assert parse_desktop_file(f2) is None


# --------------------------------------------------------------- History --

def test_parse_dnf5_history():
    out = (
        "ID Befehlszeile                   Datum und Zeit      Aktion(en)       Verändert\n"
        "91 dnf upgrade --refresh --assume 2026-12-06 06:51:14 E, I, U                 26\n"
        "90 dnf install ./discord.rpm      2026-12-05 19:18:01 I                        3\n"
        "1  | 01.12.2026 10:33 | Upgrade | glibc-2.42\n"
        "2  | 28.11.2026 09:00 | Install | firefox-135.0\n"
    )
    items = parse_dnf5_history(out)
    assert len(items) == 4
    assert items[0]["id"] == 91
    assert items[0]["action"] == "E, I, U"
    assert items[0]["count"] == 26
    assert items[2]["id"] == 1
    assert items[2]["action"] == "Upgrade"


def test_parse_journal_size():
    assert parse_journal_size("Archived and active journals take up 1.3G in the file system.") == int(1.3 * 1024**3)
    assert parse_journal_size("Archived and active journals take up 512.0M in the file system.") == int(512.0 * 1024**2)
    assert parse_journal_size("100B") == 100
    assert parse_journal_size("nichts") is None