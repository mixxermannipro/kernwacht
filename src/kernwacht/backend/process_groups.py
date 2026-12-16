"""Intelligente Prozess-App-Gruppierung.

Einzelne OS-Prozesse werden NIE als Rohliste angezeigt. Diese Module bündelt
Prozesse deterministisch zu App-Gruppen:

1. systemd-Scopes / cgroups (z. B. ``app-org.gimp.GIMP-12345.scope`` → App-ID)
2. Executable-Name (mehrere Prozesse derselben Anwendung → eine Zeile)
3. Desktop-Entries (für freundliche Namen + Icons)

Alles sind reine Funktionen → einfach testbar.
"""
from __future__ import annotations

import configparser
import re
import shlex
from pathlib import Path

# systemd-Scope-Muster: "app-<id>-<instanz>.scope" bzw. "flatpak-<id>-<instanz>.scope"
_APP_SCOPE_RE = re.compile(r"^(?:~)?(?:app|flatpak)-(.+)-\d+\.scope$")
# Instanz-Suffixe, die an Executable-Namen hängen können (z. B. "firefox-1234")
_TRAILING_NUM_RE = re.compile(r"-\d+$")

DESKTOP_DIRS = [Path("/usr/share/applications"), Path("~/.local/share/applications").expanduser()]

# Prozesse, die niemals als eigene "App" erscheinen (kommen im System-Bucket land).
# Bewusst bewusst kurz gehalten: alles, was kein Scope und kein klarer Nutzer-
# Prozess ist, landet ohnehin im System-Bucket.
_SYSTEM_NAMES = {
    "systemd", "init", "kthreadd", "kworker", "ksoftirqd", "migration",
    "netns", "rcu_gp", "rcu_par_gp", "cpuhp", "offlinemem", "writeback",
    "kswapd", "khugepaged", "ksmd", "jbd2", "ext4-rpl", "xfsapi", "btrfs",
    "auditd", "rsyslogd", "dbus-daemon", "dbus-broker", "polkitd",
    "NetworkManager", "wpa_supplicant", "sshd", "cron", "crond", "atd",
    "agetty", "login", "sddm", "gdm", "systemd-udevd", "systemd-journald",
    "systemd-logind", "systemd-network", "systemd-resolved", "systemd-timesync",
    "firewalld", "ModemManager", "upower", "accounts-daemon", "colord",
    "rtkit-daemon", "switcheroo", "tlp", "thermald", "smartd", "fwupd",
    "gvfsd", "gvfs-udisks2", "gvfs-gphoto2", "gvfs-mtp", "xdg-desktop-portal",
    "pipewire", "pipewire-pulse", "wireplumber", "pulseaudio",
    "kwin_wayland", "kwin_x11", "plasmashell", "ksmserver", "kded6",
    "kglobalacceld", "powerdevil", "kwalletd6", "baloo_file", "baloo_file_extractor",
    "akonadi", "tracker", "tracker-miner", "at-spi2-registryd", "at-spi-bus-launcher",
    "gpg-agent", "ssh-agent", "gnome-keyring-daemon", "xwayland", "Xorg",
    "bash", "zsh", "fish", "sh", "dash", "tmux", "screen",
}


def parse_cgroup(text: str) -> str:
    """Inhalt von /proc/<pid>/cgroup → Scope-Name (letztes Pfad-Element).

    cgroup v2: ``0::/user.slice/.../app-org.gimp.GIMP-12345.scope``
    cgroup v1: ``1:pids:/user.slice/...`` (erste Zeile mit Pfad gewinnt)
    """
    scope = ""
    for line in (text or "").splitlines():
        _, _, path = line.partition(":")
        path = path.strip()
        if not path or path == "/":
            continue
        leaf = path.rstrip("/").rsplit("/", 1)[-1]
        if leaf:
            scope = leaf
            # v2-Zeile (0::...) ist massgeblich; v1-Zeilen nur als Fallback
            if line.startswith("0:"):
                break
    return scope


def scope_to_app(scope: str) -> str:
    """Scope-Name → App-ID (z. B. 'app-org.gimp.GIMP-12345.scope' → 'org.gimp.GIMP').

    Gibt "" zurück, wenn der Scope keine App ist (Dienste, Slizes, …).
    """
    if not scope:
        return ""
    m = _APP_SCOPE_RE.match(scope)
    if m:
        return m.group(1)
    return ""


def _exe_basename(cmd: str, name: str) -> str:
    """Laufwerk-Name aus cmdline (ohne Optionen), sonst kom(15)-Name."""
    cmd = (cmd or "").strip()
    if cmd:
        first = cmd.split()[0]
        base = first.rsplit("/", 1)[-1]
        if base and not base.startswith("-"):
            return base
    return (name or "").strip()


def _is_systemish(base: str, is_user: bool) -> bool:
    if not is_user:
        return True
    low = base.lower()
    if not low:
        return True
    for sys_name in _SYSTEM_NAMES:
        if low == sys_name.lower() or low.startswith(sys_name.lower() + "-") \
                or low.startswith(sys_name.lower() + "_"):
            return True
    return False


def _desktop_maps() -> tuple[dict[str, str], dict[str, str]]:
    """Executable-Basisname → (freundlicher Name, Icon-Name) aus Desktop-Dateien."""
    cached = getattr(_desktop_maps, "_cache", None)
    if cached is not None:
        return cached
    best: dict[str, tuple[tuple, str, str]] = {}
    for d in DESKTOP_DIRS:
        try:
            files = sorted(d.glob("*.desktop"))
        except OSError:
            continue
        for f in files:
            try:
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                cp.optionxform = str
                with open(f, encoding="utf-8", errors="replace") as fh:
                    cp.read_string("[Desktop Entry]\n" + fh.read())
                if "Desktop Entry" not in cp:
                    continue
                e = cp["Desktop Entry"]
                if e.getboolean("NoDisplay", fallback=False):
                    continue
                name_line = e.get("Name", "").strip()
                exec_line = e.get("Exec", "").strip()
                icon_line = e.get("Icon", "").strip()
                if not exec_line or not name_line:
                    continue
                try:
                    tokens = [t for t in shlex.split(exec_line) if not t.startswith("%")]
                except ValueError:
                    tokens = [t for t in exec_line.split() if not t.startswith("%")]
                if tokens and tokens[0] in ("env", "nice", "ionice", "setsid"):
                    tokens = tokens[1:]
                    while tokens and "=" in tokens[0] and not tokens[0].startswith("/"):
                        tokens = tokens[1:]
                if not tokens:
                    continue
                base = tokens[0].rsplit("/", 1)[-1]
                base = _TRAILING_NUM_RE.sub("", base)
                if not base:
                    continue
                icon = icon_line or base
                # Kürzerer, klarer Name gewinnt (z. B. „Visual Studio Code“ statt URL-Handler)
                score = (
                    1 if "url handler" in name_line.lower() else 0,
                    1 if ".urlhandler" in f.name.lower() else 0,
                    len(name_line), name_line.lower(), f.name,
                )
                prev = best.get(base)
                if prev is None or score < prev[0]:
                    best[base] = (score, name_line, icon)
            except (OSError, configparser.Error, KeyError, ValueError):
                continue
    names = {base: val[1] for base, val in best.items()}
    icons = {base: val[2] for base, val in best.items()}
    _desktop_maps._cache = (names, icons)
    return names, icons


def desktop_name_map() -> dict[str, str]:
    """Executable-Basisname → freundlicher Name aus Desktop-Dateien (gecacht)."""
    return _desktop_maps()[0]


def desktop_icon_map() -> dict[str, str]:
    """Executable-Basisname → Icon-Name aus Desktop-Dateien (gecacht)."""
    return _desktop_maps()[1]


def group_processes(procs: list[dict], own_pid: int | None = None) -> list[dict]:
    """Bündelt Prozessliste zu App-Gruppen.

    Jede Gruppe: {id, name, icon, kind, count, cpu, rss, protected, pids, top_cmd}
    Zusätzlich bekommt jeder Prozess ein Feld ``group`` (Gruppen-ID).

    ``kind`` ist "app" (Nutzer-App) oder "system" (Betriebssystem/Dienste).
    """
    from .resource_advisor import _is_protected_proc

    names = desktop_name_map()
    icons = desktop_icon_map()
    groups: dict[str, dict] = {}
    order: list[str] = []

    for p in procs or []:
        scope = str(p.get("cgroup_scope", "") or "")
        app_id = scope_to_app(scope)
        base = _exe_basename(p.get("cmd", ""), p.get("name", ""))
        is_user = bool(p.get("is_user", True))

        if app_id:
            key = "app:" + app_id
            display = names.get(base, app_id)
            icon = app_id
            kind = "app"
        elif is_user and not _is_systemish(base, is_user) and base:
            key = "exe:" + base.lower()
            display = names.get(base, base)
            icon = icons.get(base, base)
            kind = "app"
        else:
            key = "system"
            display = "System & Dienste"
            icon = "utilities-system-monitor"
            kind = "system"

        p["group"] = key
        g = groups.get(key)
        if g is None:
            g = {
                "id": key, "name": display, "icon": icon, "kind": kind,
                "count": 0, "cpu": 0.0, "rss": 0,
                "protected": kind == "system", "pids": [], "top_cmd": "",
            }
            groups[key] = g
            order.append(key)
        g["count"] += 1
        g["cpu"] = round(g["cpu"] + float(p.get("cpu", 0.0) or 0.0), 1)
        g["rss"] += int(p.get("rss", 0) or 0)
        g["pids"].append(int(p.get("pid", 0) or 0))
        if not g["top_cmd"]:
            g["top_cmd"] = str(p.get("cmd", ""))
        if kind == "app" and _is_protected_proc(p, own_pid=own_pid):
            # Geschützte Nutzerprozesse (z. B. Terminal) machen die Gruppe vorsichtig
            g["protected"] = True

    out = [groups[k] for k in order]
    apps = [g for g in out if g["kind"] == "app"]
    systems = [g for g in out if g["kind"] == "system"]
    apps.sort(key=lambda g: (-g["cpu"], -g["rss"], g["name"].lower()))
    return apps + systems