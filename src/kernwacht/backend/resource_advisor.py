"""Smart Insights: analysiert Monitor-Snapshots und Prozessliste zu
handlungsorientierten Karten – oder meldet zur Ruhe, wenn alles gut ist.

Reine Funktionen → einfach testbar.
"""
from __future__ import annotations

RAM_PRESSURE_PCT = 85.0
DISK_LOW_PCT = 15.0
HOT_CPU_TEMP = 85.0
HOT_GPU_TEMP = 85.0
HOG_CPU_PCT = 70.0
IDLE_MEM_HOG_BYTES = 250 * 1024 * 1024  # 250 MB im Leerlauf

# Prozesse, die beim intelligenten Aufräumen NIEMALS automatisch vorgeschlagen werden.
_PROTECTED_PROCS = {
    "systemd", "init", "kwin", "kwin_wayland", "plasmashell", "plasma-desktop",
    "sddm", "dbus-daemon", "dbus-broker", "pipewire", "pipewire-pulse",
    "wireplumber", "pulseaudio", "xdg-desktop-portal", "xdg-document-portal",
    "polkitd", "polkit-kde-authentication-agent-1", "ksmserver", "kded6",
    "kglobalacceld", "powerdevil", "xwayland", "wayland", "bash", "zsh",
    "fish", "sh", "dash", "konsole", "kitty", "wezterm", "wezterm-gui",
    "alacritty", "sshd", "networkmanager", "wpa_supplicant", "firewalld",
    "dockerd", "containerd", "podman", "kernwacht",
    "language_server", "code", "gnome-keyring-daemon",
    "kwalletd6", "ssh-agent", "gpg-agent", "gvfsd", "at-spi-bus-launcher",
}


def _is_protected_proc(p: dict, own_pid: int | None = None) -> bool:
    pid = int(p.get("pid", 0) or 0)
    if pid <= 100 or (own_pid and pid == own_pid):
        return True
    if not p.get("is_user", True):
        return True
    name = str(p.get("name", "")).lower().strip()
    cmd = str(p.get("cmd", "")).lower()
    if not name:
        return True
    for prot in _PROTECTED_PROCS:
        if name == prot or name.startswith(prot + "-") or name.startswith(prot + "."):
            return True
    if "kernwacht" in cmd or "kwin" in cmd or "plasmashell" in cmd:
        return True
    return False


def find_reclaimable_processes(procs: list[dict], own_pid: int | None = None) -> list[dict]:
    """Findet unnötige/inaktive Speicherfresser oder CPU-Ausreißer, die sicher beendet werden können."""
    candidates: list[dict] = []
    for p in procs or []:
        if p.get("zombie") or _is_protected_proc(p, own_pid=own_pid):
            continue
        rss = int(p.get("rss", 0) or 0)
        cpu = float(p.get("cpu", 0.0) or 0.0)
        cmd = str(p.get("cmd", ""))
        name = str(p.get("name", ""))
        reason = ""
        if rss >= IDLE_MEM_HOG_BYTES and cpu < 1.5:
            mb = max(1, rss // (1024 * 1024))
            reason = f"Inaktiver Speicherfresser ({mb} MB RAM, {cpu:.1f} % CPU)"
        elif cpu >= HOG_CPU_PCT:
            reason = f"Hohe Dauerlast ({cpu:.0f} % CPU)"
        elif rss >= 150 * 1024 * 1024 and cpu < 0.5 and any(
            k in (name + " " + cmd).lower()
            for k in ("tracker", "baloo", "akonadi", "webkitweb", "renderer", "helper")
        ):
            mb = max(1, rss // (1024 * 1024))
            reason = f"Inaktiver Hintergrund-Helfer ({mb} MB RAM)"
        if reason:
            candidates.append({
                "pid": int(p["pid"]),
                "name": name,
                "cmd": cmd,
                "rss": rss,
                "cpu": cpu,
                "reason": reason,
            })
    candidates.sort(key=lambda x: (-x["rss"], -x["cpu"]))
    return candidates[:15]


def analyze(snap: dict, procs: list[dict], cpu_history: list[float] | None = None) -> list[dict]:
    """Liefert eine Liste von Insight-Dicts (leer = alles optimal).

    Jeder Insight: {id, severity, title, text, actions:[{id,label,payload}]}
    """
    insights: list[dict] = []
    mem = snap.get("mem", {})
    cpu = snap.get("cpu", {})
    gpus = snap.get("gpu", [])
    disks = snap.get("disks", [])

    # 1) Ressourcenfresser: anhaltend hohe CPU (History) oder Einzel-Ausreißer
    sustained_high = False
    if cpu_history and len(cpu_history) >= 3:
        recent = cpu_history[-3:]
        if all(v > 60.0 for v in recent):
            sustained_high = True
    hogs = [p for p in procs if p.get("cpu", 0) > HOG_CPU_PCT and not p.get("zombie")]
    if sustained_high or hogs:
        top = hogs[:2] if hogs else []
        if top:
            text = f"{top[0]['name']} braucht gerade ungewöhnlich viel Rechenleistung."
        else:
            text = "Dein Gerät ist gerade stark ausgelastet."
        actions = [{"id": "terminate", "label": "App beenden",
                    "payload": [p["pid"] for p in top]}] if top else []
        insights.append({
            "id": "cpu-hog", "severity": "warn",
            "title": "Gerät stark ausgelastet",
            "text": text, "actions": actions,
        })

    # 2) Speicher- & Swap-Druck (ehrlich: Top-Verbraucher zeigen, kein Fake-Cleaner)
    ram_pct = mem.get("percent", 0)
    swap_used = mem.get("swap_used_kb", 0)
    swap_total = mem.get("swap_total_kb", 0)
    swap_pct = (swap_used / swap_total * 100) if swap_total else 0
    if ram_pct > RAM_PRESSURE_PCT or swap_pct > 50:
        top3 = sorted(procs, key=lambda p: -p.get("rss", 0))[:1]
        if top3:
            gb = top3[0]["rss"] / 1024 / 1024
            text = (f"{top3[0]['name']} braucht gerade ungewöhnlich viel "
                    f"Arbeitsspeicher (ca. {gb:.1f} GB).".replace(".", ","))
        else:
            text = "Dein Arbeitsspeicher ist gerade fast voll."
        insights.append({
            "id": "mem-pressure", "severity": "warn",
            "title": "Arbeitsspeicher wird knapp",
            "text": text,
            "actions": [],
        })

    # 3) Temperatur-Spitzen
    cpu_temp = cpu.get("temp")
    if cpu_temp and cpu_temp > HOT_CPU_TEMP:
        insights.append({
            "id": "thermal-cpu", "severity": "warn",
            "title": "CPU sehr warm",
            "text": f"Der CPU-Sensor meldet {cpu_temp:.0f} °C. Prüfe Lüftung und Hintergrundlast.",
            "actions": [],
        })
    for g in gpus:
        gt = g.get("temp")
        if gt and gt > HOT_GPU_TEMP:
            insights.append({
                "id": f"thermal-gpu-{g.get('card')}", "severity": "warn",
                "title": "Grafikkarte sehr warm",
                "text": f"{g.get('name', 'GPU')} meldet {gt:.0f} °C.",
                "actions": [],
            })

    # 4) Knapper Festplattenspeicher
    for d in disks:
        if d.get("percent", 0) >= (100 - DISK_LOW_PCT):
            insights.append({
                "id": f"disk-{d.get('mount')}", "severity": "warn",
                "title": "Festplatte wird voll",
                "text": f"Dein Speicherplatz ist zu {d['percent']:.0f} % belegt. Aufräumen in den Einstellungen hilft.",
                "actions": [],
            })

    # 5) Zombie-/hängende Prozesse
    zombies = [p for p in procs if p.get("zombie")]
    if len(zombies) > 3:
        insights.append({
            "id": "zombies", "severity": "info",
            "title": "Mehrere hängende Prozesse",
            "text": f"{len(zombies)} Prozesse beenden nicht sauber (Zombie). Ein Neustart der betroffenen App hilft.",
            "actions": [],
        })

    return insights