"""Sicherheitstests für den Privileged Helper: nur Whitelist, keine Injection."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from kernwacht.backend import privileged_helper as ph
from kernwacht.backend.util import valid_pkg_name, valid_flatpak_ref


def test_helper_exists_in_repo():
    assert ph.HELPER_CANDIDATES[-1].exists(), "kernwacht-helper fehlt in data/"


def test_unknown_subcommand_rejected():
    assert ph.build_argv("rm", ["-rf", "/"]) is None
    assert ph.build_argv("shell", []) is None
    assert ph.build_argv("", []) is None


def test_injection_in_pkg_names_rejected():
    for evil in ["; rm -rf /", "pkg && evil", "pkg|nc x", "$(id)", "pkg`id`",
                 "../etc/passwd", "pkg\nrm", "a b", "pkg;id", "pkg'or'1'='1"]:
        assert not valid_pkg_name(evil), f"muss abgelehnt werden: {evil!r}"
    assert valid_pkg_name("firefox")
    assert valid_pkg_name("python3-libs")
    assert valid_pkg_name("kernel-core")
    assert valid_pkg_name("gcc-c++.x86_64")


def test_argv_rejects_injection_args():
    # Selbst beim whitelisted Subkommando: böse Argumente fliegen raus
    assert ph.build_argv("dnf-remove", ["firefox; rm -rf /"]) is None
    assert ph.build_argv("dnf-upgrade", ["pkg && curl evil"]) is None
    assert ph.build_argv("dnf-remove", ["../etc/shadow"]) is None


def test_arity_enforced():
    assert ph.build_argv("dnf-remove", []) is None          # braucht mind. 1
    assert ph.build_argv("dnf-autoremove", ["extra"]) is None
    assert ph.build_argv("reboot", ["--i-am-root"]) is None
    assert ph.build_argv("journal-vacuum", ["30d"]) is None


def test_configure_passwordless_validation():
    # Gültige Aufrufe erzeugen argv über den configure-Starter
    argv = ph.build_argv("configure-passwordless", ["enable", "testuser"])
    assert argv is not None
    assert argv[1].endswith("kernwacht-helper-configure")
    assert argv[2:] == ["configure-passwordless", "enable", "testuser"]
    argv2 = ph.build_argv("configure-passwordless", ["disable", "testuser"])
    assert argv2 is not None and "disable" in argv2
    # Böse Benutzernamen / Modi werden strikt abgelehnt
    for evil_user in ["root; rm -rf /", "a b", "../etc", "-root", "Root", "a/b", "a.b", "", "a" * 40]:
        assert ph.build_argv("configure-passwordless", ["enable", evil_user]) is None, evil_user
    assert ph.build_argv("configure-passwordless", ["vielleicht", "testuser"]) is None
    assert ph.build_argv("configure-passwordless", ["enable"]) is None
    assert ph.build_argv("configure-passwordless", ["enable", "testuser", "extra"]) is None
    assert ph.valid_username("testuser")
    assert ph.valid_username("_test-user1")
    assert not ph.valid_username("0root")


def test_passwordless_rule_content_is_exact_and_scoped(tmp_path, monkeypatch):
    content = ph.passwordless_rule_content("testuser")
    assert content is not None
    # Nur die Update-Aktion, nur dieser Benutzer, nur wheel-Mitglieder
    assert content.count("org.kernwacht.update") == 1
    assert 'subject.user == "testuser"' in content
    assert 'subject.isInGroup("wheel")' in content
    assert "polkit.Result.YES" in content
    assert "org.kernwacht.manage" not in content
    assert "org.kernwacht.configure-policy" not in content
    assert ph.passwordless_rule_content("testuser; rm") is None

    # Echter Systemzustand: nur exakt passende Datei gilt als aktiv
    rule = tmp_path / "50-kernwacht-updates.rules"
    monkeypatch.setattr(ph, "POLKIT_RULE_PATH", rule)
    assert ph.passwordless_enabled("testuser") is False
    rule.write_text(content, encoding="utf-8")
    assert ph.passwordless_enabled("testuser") is True
    assert ph.passwordless_enabled("anderer") is False
    rule.write_text(content.replace("testuser", "anderer"), encoding="utf-8")
    assert ph.passwordless_enabled("testuser") is False


def test_starter_selection_by_category():
    # Update-Aktionen → Update-Starter, Verwaltung → Manage-Starter
    upd = ph.build_argv("dnf-upgrade", ["firefox"])
    assert upd is not None and upd[1].endswith("kernwacht-helper-update")
    fw = ph.build_argv("fwupd-update-one", ["fw1"])
    assert fw is not None and fw[1].endswith("kernwacht-helper-update")
    assert ph.build_argv("fwupd-update-one", ["fw1; rm"]) is None
    fp1 = ph.build_argv("flatpak-update-one-system", ["org.videolan.VLC"])
    assert fp1 is not None and fp1[1].endswith("kernwacht-helper-update")
    assert ph.build_argv("flatpak-update-one-system", ["böse;ref"]) is None
    man = ph.build_argv("dnf-remove", ["vlc"])
    assert man is not None and man[1].endswith("kernwacht-helper-manage")
    rb = ph.build_argv("reboot", [])
    assert rb is not None and rb[1].endswith("kernwacht-helper-manage")


def test_valid_flatpak_ref():
    assert valid_flatpak_ref("org.mozilla.firefox")
    assert valid_flatpak_ref("org.gimp.GIMP/x86_64/master")
    assert not valid_flatpak_ref("org.mozilla.firefox; rm")
    assert not valid_flatpak_ref("$(id)")


def test_dnf_upgrade_zero_args_allowed():
    argv = ph.build_argv("dnf-upgrade", [])
    assert argv is not None
    assert argv[-1] == "dnf-upgrade"


def test_helper_script_blocks_protected_and_traversal():
    import subprocess
    helper = str(ph.HELPER_CANDIDATES[-1])

    r1 = subprocess.run([helper, "unknown-cmd"], capture_output=True, text=True)
    assert r1.returncode == 2

    r2 = subprocess.run([helper, "dnf-remove", "systemd"], capture_output=True, text=True)
    assert r2.returncode == 2
    assert "Geschütztes" in r2.stderr

    r3 = subprocess.run([helper, "dnf-remove", "kernel-core"], capture_output=True, text=True)
    assert r3.returncode == 2

    # Unbekannte/Entfernte Subkommandos werden immer abgelehnt
    r4 = subprocess.run([helper, "antigravity-install", "/etc/passwd"], capture_output=True, text=True)
    assert r4.returncode == 2
    r5 = subprocess.run([helper, "configure-passwordless", "enable", "root; rm"], capture_output=True, text=True)
    assert r5.returncode == 2

    # Starter-Skripte lassen nur ihre Kategorie durch (direkter Aufruf als Benutzer)
    data_dir = Path(helper).parent
    upd_shim = str(data_dir / "kernwacht-helper-update")
    man_shim = str(data_dir / "kernwacht-helper-manage")
    cfg_shim = str(data_dir / "kernwacht-helper-configure")
    assert subprocess.run([upd_shim, "dnf-remove", "vlc"], capture_output=True, text=True).returncode == 2
    assert subprocess.run([man_shim, "dnf-upgrade"], capture_output=True, text=True).returncode == 2
    assert subprocess.run([cfg_shim, "dnf-upgrade"], capture_output=True, text=True).returncode == 2
    assert subprocess.run([cfg_shim, "configure-passwordless", "enable", "böse;name"],
                          capture_output=True, text=True).returncode == 2

    # Haupthelper ohne passende Kategorie-Kennzeichnung führt nichts aus
    import os as _os
    env = dict(_os.environ, KERNWACHT_ACTION="update")
    r6 = subprocess.run([helper, "dnf-remove", "vlc"], capture_output=True, text=True, env=env)
    assert r6.returncode == 2

    txt = Path(helper).read_text(encoding="utf-8")
    assert "exec fwupdmgr refresh" not in txt
    assert "exec fwupdmgr update" in txt
    assert "50-kernwacht-updates.rules" in txt

    pol_argv = ph.build_argv("configure-passwordless", ["enable", "testuser"])
    assert pol_argv is not None and pol_argv[1].endswith("kernwacht-helper-configure")
    assert ph.build_argv("configure-passwordless", ["enable"]) is None

    inst_argv = ph.build_argv("dnf-install", ["vlc"])
    assert inst_argv is not None and inst_argv[-2:] == ["dnf-install", "vlc"]
    assert ph.build_argv("dnf-install", ["vlc; rm -rf /"]) is None
    assert ph.build_argv("dnf-install", []) is None

    # OpenWhispr-Installation: nur Updates-Kategorie, nur schlichte Versionen
    ow_argv = ph.build_argv("openwhispr-install", ["1.12.7"])
    assert ow_argv is not None and ow_argv[1].endswith("kernwacht-helper-update")
    assert ow_argv[-2:] == ["openwhispr-install", "1.12.7"]
    assert ph.STARTER_FOR_ACTION["openwhispr-install"] == "kernwacht-helper-update"
    assert "openwhispr-install" in ph.UPDATE_ACTIONS
    assert "openwhispr-install" not in ph.MANAGE_ACTIONS
    for evil in ["1.2", "v1.2.3", "1.2.3;id", "../1.2.3", "", "1.2.3.4", "a.b.c"]:
        assert ph.build_argv("openwhispr-install", [evil]) is None, evil
    # Bash-Helfer: ungültige Version und fehlende Kategorie werden abgewiesen
    assert subprocess.run([helper, "openwhispr-install", "1.2.3; rm -rf /"],
                          capture_output=True, text=True).returncode == 2
    assert subprocess.run([helper, "openwhispr-install", "1.12.7"],
                          capture_output=True, text=True).returncode == 2
    # Starter der Verwaltungskategorie lässt den Schritt nicht durch
    assert subprocess.run([man_shim, "openwhispr-install", "1.12.7"],
                          capture_output=True, text=True).returncode == 2
    # Ziel und Staging sind im Helfer fest verdrahtet und enthalten keine
    # freien Pfadargumente des Aufrufers
    assert '/opt/OpenWhispr' in txt
    assert 'stage-openwhispr-' in txt

    svc_argv = ph.build_argv("service-restart", ["bluetooth.service"])
    assert svc_argv is not None and svc_argv[-2:] == ["service-restart", "bluetooth.service"]
    assert ph.build_argv("service-restart", ["bad;id"]) is None
    assert ph.build_argv("service-restart", ["foo.bar"]) is None

def test_multi_distro_helper_commands():
    import subprocess

    helper = str(ph.HELPER_CANDIDATES[-1])
    data_dir = Path(helper).parent

    # apt/zypper: nur validierte Paketnamen, Starter ist der Update-Starter
    apt_argv = ph.build_argv("apt-upgrade", ["firefox", "g++-13"])
    assert apt_argv is not None and apt_argv[1].endswith("kernwacht-helper-update")
    assert apt_argv[-3:] == ["apt-upgrade", "firefox", "g++-13"]
    assert ph.build_argv("apt-upgrade", []) is None
    assert ph.build_argv("apt-upgrade", ["firefox; rm -rf /"]) is None
    assert ph.build_argv("apt-upgrade", ["../../etc/passwd"]) is None

    zypper_argv = ph.build_argv("zypper-upgrade", ["kernel-default"])
    assert zypper_argv is not None and zypper_argv[-2:] == ["zypper-upgrade", "kernel-default"]
    assert ph.build_argv("zypper-upgrade", ["a|b"]) is None

    # pacman: immer Voll-Upgrade ohne Argumente
    pacman_argv = ph.build_argv("pacman-upgrade", [])
    assert pacman_argv is not None and pacman_argv[-1] == "pacman-upgrade"
    assert ph.build_argv("pacman-upgrade", ["firefox"]) is None

    for sub in ("apt-upgrade", "pacman-upgrade", "zypper-upgrade"):
        assert sub in ph.UPDATE_ACTIONS
        assert ph.STARTER_FOR_ACTION[sub] == "kernwacht-helper-update"

    # Bash-Ebene: ungültige Namen und falsche Kategorie werden abgewiesen
    assert subprocess.run([helper, "apt-upgrade", "boese;id"],
                          capture_output=True, text=True).returncode == 2
    assert subprocess.run([helper, "pacman-upgrade", "extra"],
                          capture_output=True, text=True).returncode == 2
    man_shim = str(data_dir / "kernwacht-helper-manage")
    assert subprocess.run([man_shim, "apt-upgrade", "firefox"],
                          capture_output=True, text=True).returncode == 2
    assert subprocess.run([man_shim, "pacman-upgrade"],
                          capture_output=True, text=True).returncode == 2
