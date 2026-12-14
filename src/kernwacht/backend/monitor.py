"""System-Monitor: liest direkt aus /proc und /sys – kein Polling-Overhead,
keine Subprozess-Spams. Alle Parser sind reine Funktionen (gut testbar)."""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .process_groups import group_processes, parse_cgroup

# ---------------------------------------------------------------- Parser --

def parse_meminfo(text: str) -> dict[str, int]:
    """'MemTotal:  32635680 kB' -> {'mem_total_kb': 32635680, ...}"""
    out: dict[str, int] = {}
    mapping = {
        "MemTotal": "mem_total_kb", "MemFree": "mem_free_kb",
        "MemAvailable": "mem_available_kb", "Buffers": "buffers_kb",
        "Cached": "cached_kb", "SwapTotal": "swap_total_kb",
        "SwapFree": "swap_free_kb", "SwapCached": "swap_cached_kb",
        "SReclaimable": "sreclaimable_kb", "Shmem": "shmem_kb",
    }
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        key = key.strip()
        if key in mapping:
            parts = rest.split()
            if parts:
                try:
                    out[mapping[key]] = int(parts[0])
                except ValueError:
                    pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
    return out


def parse_cpu_line(line: str) -> dict[str, int] | None:
    """"cpu 100 5 30 ..." -> {"user":100,...} ; gibt None für Nicht-CPU-Zeilen."""
    parts = line.split()
    if not parts or not parts[0].startswith("cpu"):
        return None
    names = ["user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal"]
    values = {}
    for i, name in enumerate(names):
        values[name] = int(parts[i + 1]) if len(parts) > i + 1 else 0
    values["total"] = sum(values.values())
    values["label"] = parts[0]
    return values


def cpu_percent(prev: dict[str, int], cur: dict[str, int]) -> float:
    """Prozent-Auslastung aus zwei /proc/stat-Snapshots."""
    dt = cur["total"] - prev["total"]
    if dt <= 0:
        return 0.0
    idle = cur["idle"] + cur.get("iowait", 0) - prev["idle"] - prev.get("iowait", 0)
    return max(0.0, min(100.0, (1.0 - idle / dt) * 100.0))


def parse_net_dev(text: str) -> dict[str, tuple[int, int]]:
    """'/proc/net/dev' -> {iface: (rx_bytes, tx_bytes)} ohne 'lo'."""
    out: dict[str, tuple[int, int]] = {}
    for line in text.splitlines()[2:]:
        iface, _, rest = line.partition(":")
        iface = iface.strip()
        if not iface or iface == "lo":
            continue
        f = rest.split()
        if len(f) >= 9:
            try:
                out[iface] = (int(f[0]), int(f[8]))
            except ValueError:
                pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
    return out


def parse_diskstats(text: str) -> dict[str, tuple[int, int]]:
    """'/proc/diskstats' -> {disk: (sectors_read, sectors_written)} für ganze Platten."""
    import re
    whole = re.compile(r"^(sd[a-z]+|nvme\d+n\d+|mmcblk\d+|vd[a-z])$")
    out: dict[str, tuple[int, int]] = {}
    for line in text.splitlines():
        f = line.split()
        if len(f) < 10:
            continue
        name = f[2]
        if not whole.match(name):
            continue
        try:
            out[name] = (int(f[5]), int(f[9]))
        except ValueError:
            pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
    return out


def parse_process_stat(raw: str) -> dict | None:
    """Inhalt von /proc/<pid>/stat → dict. uid/cpu-Felder sind Rohwerte (Jiffies)."""
    lp = raw.find("(")
    rp = raw.rfind(")")
    if lp < 0 or rp < lp:
        return None
    comm = raw[lp + 1:rp]
    fields = raw[rp + 2:].split()
    if len(fields) < 20:
        return None
    try:
        return {
            "comm": comm,
            "state": fields[0],            # Field 3
            "ppid": int(fields[1]),        # Field 4
            "pgrp": int(fields[2]),
            "utime": int(fields[10]),      # Field 13
            "stime": int(fields[11]),      # Field 14
            "cutime": int(fields[12]),
            "cstime": int(fields[13]),
            "priority": int(fields[14]),   # Field 17
            "nice": int(fields[15]),       # Field 18
            "num_threads": int(fields[16]),
            "startticks": int(fields[19]),
            "vsize": int(fields[20]) if len(fields) > 20 else 0,
        }
    except (ValueError, IndexError):
        return None


def statm_rss_bytes(text: str, page_size: int = 4096) -> int:
    f = text.split()
    return int(f[1]) * page_size if len(f) > 1 else 0


def classify_gpu(card_dir: Path) -> dict | None:
    """Liest AMD-GPU-Telemetrie aus sysfs. Gibt None zurück, wenn keine GPU.

    `card_dir` ist z. B. /sys/class/drm/card1; die Telemetrie-Dateien
    (uevent, gpu_busy_percent, …) liegen am PCI-Gerät darunter.
    """
    uevent = card_dir / "device" / "uevent"
    driver = ""
    pci_id = ""
    try:
        for line in uevent.read_text(errors="replace").splitlines():
            if line.startswith("DRIVER="):
                driver = line.split("=", 1)[1].strip()
            elif line.startswith("PCI_ID="):
                pci_id = line.split("=", 1)[1].strip()
    except OSError:
        return None
    if driver != "amdgpu":
        return None
    info: dict = {"card": card_dir.name.replace("card", ""), "driver": driver, "pci_id": pci_id}
    dev = card_dir / "device"
    def _read_int(p: Path):
        try:
            return int(p.read_text(errors="replace").strip())
        except (OSError, ValueError):
            return None
    info["busy"] = _read_int(dev / "gpu_busy_percent")
    info["vram_used"] = _read_int(dev / "mem_info_vram_used")
    info["vram_total"] = _read_int(dev / "mem_info_vram_total")
    hwmon = dev / "hwmon"
    if hwmon.is_dir():
        for h in hwmon.iterdir():
            t = _read_int(h / "temp1_input")
            info["temp"] = round(t / 1000, 1) if t is not None else None  # m°C → °C
            p = _read_int(h / "power1_average")
            if p is None:
                p = _read_int(h / "power1_input")
            # amdgpu meldet µW → in mW umrechnen (QML teilt durch 1000 → W)
            info["power_mw"] = p // 1000 if p is not None else None
            break
    return info


def read_pid_uid(pid_dir: Path) -> int | None:
    try:
        for line in (pid_dir / "status").read_text(errors="replace").splitlines():
            if line.startswith("Uid:"):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
    return None


def pid_cmdline(pid_dir: Path) -> str:
    try:
        raw = (pid_dir / "cmdline").read_bytes()
        parts = [p for p in raw.split(b"\0") if p]
        if parts:
            return " ".join(p.decode("utf-8", "replace") for p in parts[:6])
    except OSError:
        pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
    return ""


# ------------------------------------------------------- Monitor-Service --

class MonitorService(QObject):
    """Sammelt Snapshots. Timer läuft NUR, wenn start() aufgerufen wird
    (QML pausiert bei Focus-verlust / fremdem Tab → 0 % Idle-CPU)."""

    tick = Signal("QVariant")          # Snapshot-Dict
    processTick = Signal("QVariant")   # Prozessliste

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._interval_ms = 1500
        self._timer.timeout.connect(self._collect)
        self._prev_cpu: dict[str, int] = parse_cpu_line("cpu 0 0 0 0 0 0 0 0 0 0") or {}
        self._prev_net: dict[str, tuple[int, int]] = {}
        self._prev_disk: dict[str, tuple[int, int]] = {}
        self._prev_procs: dict[int, tuple[int, float]] = {}  # pid -> (ticks, ts)
        self._proc_meta_cache: dict[tuple[int, int], tuple[str, int, bool, str]] = {}  # (pid, startticks) -> (cmd, uid, is_user, cgroup_scope)
        self._prev_t = 0.0
        self._last_procs_t = 0.0
        self._last_procs: list[dict] = []
        self._clock_tck = os.sysconf("SC_CLK_TCK")
        self._page_kb = os.sysconf("SC_PAGE_SIZE") // 1024
        self._gpu_names: dict[str, str] = {}
        self._gpu_names_ready = False
        self._sys_info = self._read_system_info()
        self._last_snapshot: dict = {}
        self._cpu_history: list[float] = []
        self._procs_enabled = True

    # -- Steuerung ----------------------------------------------------------
    def setInterval(self, ms: int) -> None:
        # Mindestens 1,5 s – der Monitor soll die CPU nicht unnötig belasten.
        self._interval_ms = max(1500, int(ms))
        if self._timer.isActive():
            self._timer.setInterval(self._interval_ms)

    @Slot()
    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start(self._interval_ms)
            self._collect()

    @Slot()
    def stop(self) -> None:
        self._timer.stop()

    @Slot(result=bool)
    def isRunning(self) -> bool:
        return self._timer.isActive()

    @property
    def last_snapshot(self) -> dict:
        return self._last_snapshot

    # -- Snapshots ----------------------------------------------------------
    def _collect(self) -> None:
        now = time.monotonic()
        dt = now - self._prev_t if self._prev_t else None
        snap: dict = {"ts": now}

        # CPU
        try:
            stat_text = Path("/proc/stat").read_text(errors="replace")
        except OSError:
            stat_text = ""
        cur_cpu = parse_cpu_line(
            next((l for l in stat_text.splitlines() if l.startswith("cpu ")), "cpu 0 0 0 0 0 0 0 0 0 0")
        ) or {}
        cores = []
        for line in stat_text.splitlines():
            if line.startswith("cpu") and len(line) > 3 and line[3] != " ":
                c = parse_cpu_line(line)
                if c:
                    cores.append(c)
        prev_cores = getattr(self, "_prev_cores", [])
        core_percents = []
        for i, c in enumerate(cores):
            if i < len(prev_cores) and dt:
                core_percents.append(round(cpu_percent(prev_cores[i], c), 1))
            else:
                core_percents.append(0.0)
        self._prev_cores = cores
        cpu_pct = cpu_percent(self._prev_cpu, cur_cpu) if self._prev_cpu and dt else 0.0
        self._prev_cpu = cur_cpu
        self._cpu_history.append(cpu_pct)
        if len(self._cpu_history) > 60:
            self._cpu_history = self._cpu_history[-60:]
        snap["cpu"] = {
            "percent": round(cpu_pct, 1),
            "per_core": core_percents,
            "cores": len(cores),
            "freq_mhz": self._read_cpu_freq(),
            "temp": self._read_hwmon_temp("k10temp"),
            "history": list(self._cpu_history),
        }

        # RAM / Swap
        try:
            mem = parse_meminfo(Path("/proc/meminfo").read_text(errors="replace"))
        except OSError:
            mem = {}
        total = mem.get("mem_total_kb", 0)
        avail = mem.get("mem_available_kb", 0)
        snap["mem"] = {
            "total_kb": total,
            "used_kb": max(0, total - avail),
            "available_kb": avail,
            "cache_kb": mem.get("cached_kb", 0) + mem.get("buffers_kb", 0) + mem.get("sreclaimable_kb", 0),
            "percent": round((total - avail) / total * 100, 1) if total else 0.0,
            "swap_total_kb": mem.get("swap_total_kb", 0),
            "swap_used_kb": max(0, mem.get("swap_total_kb", 0) - mem.get("swap_free_kb", 0)),
            "zram": self._has_zram(),
        }

        # GPU (direkt aus sysfs, sehr billig)
        gpus = []
        try:
            for card in sorted(Path("/sys/class/drm").glob("card[0-9]")):
                g = classify_gpu(card)
                if g:
                    g["name"] = self._gpu_name(g)
                    gpus.append(g)
        except OSError:
            pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
        snap["gpu"] = gpus

        # Netzwerk
        try:
            net = parse_net_dev(Path("/proc/net/dev").read_text(errors="replace"))
        except OSError:
            net = {}
        rx = sum(v[0] for v in net.values())
        tx = sum(v[1] for v in net.values())
        if dt and self._prev_net:
            snap["net"] = {
                "rx_bps": max(0, int((rx - sum(v[0] for v in self._prev_net.values())) / dt)),
                "tx_bps": max(0, int((tx - sum(v[1] for v in self._prev_net.values())) / dt)),
            }
        else:
            snap["net"] = {"rx_bps": 0, "tx_bps": 0}
        self._prev_net = net

        # Disk-I/O + Belegung
        try:
            disk = parse_diskstats(Path("/proc/diskstats").read_text(errors="replace"))
        except OSError:
            disk = {}
        if dt and self._prev_disk:
            r = sum(max(0, v[0] - self._prev_disk.get(k, (0, 0))[0]) for k, v in disk.items())
            w = sum(max(0, v[1] - self._prev_disk.get(k, (0, 0))[1]) for k, v in disk.items())
            snap["disk_io"] = {"read_bps": int(r * 512 / dt), "write_bps": int(w * 512 / dt)}
        else:
            snap["disk_io"] = {"read_bps": 0, "write_bps": 0}
        self._prev_disk = disk
        snap["disks"] = self._read_disks()

        # Temperaturen (NVMe)
        snap["nvme_temp"] = self._read_hwmon_temp("nvme")
        snap["system"] = dict(self._sys_info, uptime_sec=self._read_uptime())

        # Prozesse vor tick.emit sammeln, damit Smart Insights aktuelle Prozessdaten sehen
        if self._procs_enabled and (not self._last_procs_t or (now - self._last_procs_t) >= 1.0):
            self._collect_processes(snap, (now - self._last_procs_t) if self._last_procs_t else 1.0)
            self._last_procs_t = now
        else:
            snap["procs"] = self._last_procs
            snap["app_groups"] = self._last_snapshot.get("app_groups", [])
        procs_list = snap.get("procs", [])
        snap["proc_stats"] = {
            "total": len(procs_list),
            "user": sum(1 for p in procs_list if p.get("is_user")),
            "running": sum(1 for p in procs_list if p.get("state") == "R"),
            "zombies": sum(1 for p in procs_list if p.get("zombie")),
        }

        self._last_snapshot = snap
        self._prev_t = now
        self.tick.emit(snap)

    def _collect_processes(self, snap: dict, dt: float) -> None:
        procs = []
        my_uid = os.getuid()
        now = time.monotonic()
        seen = {}
        seen_meta = set()
        try:
            pids = [p for p in os.listdir("/proc") if p.isdigit()]
        except OSError:
            pids = []
        for pid_s in pids:
            pid = int(pid_s)
            pid_dir = Path("/proc") / pid_s
            try:
                raw = (pid_dir / "stat").read_text(errors="replace")
            except OSError:
                continue
            st = parse_process_stat(raw)
            if not st:
                continue
            ticks = st["utime"] + st["stime"]
            prev = self._prev_procs.get(pid)
            cpu = 0.0
            if prev:
                d_ticks = ticks - prev[0]
                d_t = now - prev[1]
                if d_t > 0 and d_ticks >= 0:
                    cpu = round(d_ticks / self._clock_tck / d_t * 100.0, 1)
            self._prev_procs[pid] = (ticks, now)
            seen[pid] = True
            try:
                statm = (pid_dir / "statm").read_text(errors="replace")
                rss = statm_rss_bytes(statm, self._page_kb * 1024)
            except OSError:
                rss = 0
            meta_key = (pid, st["startticks"])
            seen_meta.add(meta_key)
            meta = self._proc_meta_cache.get(meta_key)
            if meta is None:
                cmd = pid_cmdline(pid_dir)
                uid = read_pid_uid(pid_dir)
                uid_val = uid if uid is not None else my_uid
                is_user = (uid == my_uid) if uid is not None else True
                try:
                    scope = parse_cgroup((pid_dir / "cgroup").read_text(errors="replace"))
                except OSError:
                    scope = ""
                meta = (cmd, uid_val, is_user, scope)
                self._proc_meta_cache[meta_key] = meta
            cmd, uid_val, is_user, cgroup_scope = meta
            procs.append({
                "pid": pid, "ppid": st["ppid"], "threads": st["num_threads"],
                "name": st["comm"], "cmd": cmd, "state": st["state"],
                "cpu": cpu, "rss": rss, "nice": st["nice"],
                "priority": st["priority"], "user_id": uid_val,
                "is_user": is_user, "vram": None,
                "zombie": st["state"] == "Z",
                "cgroup_scope": cgroup_scope,
            })
        # weggefallene PIDs aufräumen
        self._prev_procs = {p: v for p, v in self._prev_procs.items() if p in seen}
        self._proc_meta_cache = {k: v for k, v in self._proc_meta_cache.items() if k in seen_meta}
        procs.sort(key=lambda x: (-x["cpu"], -x["rss"]))
        top_procs = procs[:400]
        self._last_procs = top_procs
        snap["procs"] = top_procs
        # Intelligente App-Gruppierung (eine Zeile pro App, nie Rohliste)
        snap["app_groups"] = group_processes(top_procs, own_pid=os.getpid())
        self.processTick.emit(top_procs)

    def _read_system_info(self) -> dict[str, str]:
        os_name = "Fedora Linux"
        try:
            for line in Path("/etc/os-release").read_text(errors="replace").splitlines():
                if line.startswith("PRETTY_NAME="):
                    os_name = line.split("=", 1)[1].strip().strip('"')
                    break
        except OSError:
            pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
        cpu_model = ""
        try:
            for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
                if line.startswith("model name"):
                    cpu_model = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
        return {
            "os": os_name,
            "kernel": os.uname().release,
            "cpu_model": cpu_model,
        }

    def _read_uptime(self) -> int:
        try:
            return int(float(Path("/proc/uptime").read_text(errors="replace").split()[0]))
        except (OSError, ValueError, IndexError):
            return 0

    # -- Helpers -------------------------------------------------------------
    def _read_cpu_freq(self):
        try:
            base = Path("/sys/devices/system/cpu/cpu0/cpufreq")
            for f in ("scaling_cur_freq", "cpuinfo_cur_freq"):
                p = base / f
                if p.exists():
                    return round(int(p.read_text(errors="replace").strip()) / 1000)
        except (OSError, ValueError):
            pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
        return None

    def _read_hwmon_temp(self, name_filter: str):
        """Erste passende hwmon-Temperatur in °C (z.B. 'k10temp' oder 'nvme')."""
        try:
            for h in Path("/sys/class/hwmon").iterdir():
                try:
                    name = (h / "name").read_text(errors="replace").strip()
                except OSError:
                    continue
                if name == name_filter or (name_filter == "nvme" and name.startswith("nvme")):
                    t = h / "temp1_input"
                    if t.exists():
                        return round(int(t.read_text(errors="replace").strip()) / 1000, 1)
        except OSError:
            pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
        return None

    # Echte Dateisysteme (keine Pseudo-FS), dedupliziert pro Gerät
    _PSEUDO_FS = {
        "proc", "sysfs", "devpts", "devtmpfs", "tmpfs", "squashfs", "cgroup",
        "cgroup2", "pstore", "bpf", "autofs", "mqueue", "hugetlbfs", "debugfs",
        "securityfs", "tracefs", "configfs", "fusectl", "ramfs", "efivarfs",
        "binfmt_misc", "fuse.gvfsd-fuse", "fuse.portal", "overlay",
    }

    def _read_disks(self) -> list[dict]:
        """Belegte echte Laufwerke: mount, total, free, percent (Belegung)."""
        out: list[dict] = []
        seen: set = set()
        try:
            lines = Path("/proc/mounts").read_text(errors="replace").splitlines()
        except OSError:
            return out
        for line in lines:
            f = line.split()
            if len(f) < 3:
                continue
            src, mount, fstype = f[0], f[1], f[2]
            if fstype in self._PSEUDO_FS:
                continue
            if not src.startswith("/dev/") and fstype not in ("btrfs", "ext4", "xfs", "vfat", "exfat", "f2fs"):
                continue
            # Escape-Sequenzen aus /proc/mounts zurücksetzen
            mount = (mount.replace("\\040", " ").replace("\\011", "\t")
                         .replace("\\012", "\n").replace("\\134", "\\"))
            # btrfs-Subvolumes teilen sich das Gerät → pro Mount zeigen
            key = (src, mount) if fstype == "btrfs" else src
            if key in seen:
                continue
            try:
                du = shutil.disk_usage(mount)
            except OSError:
                continue
            seen.add(key)
            out.append({
                "mount": mount,
                "total": du.total,
                "free": du.free,
                "used": du.used,
                "percent": round(du.used / du.total * 100, 1) if du.total else 0.0,
            })
        out.sort(key=lambda d: (-d["total"], d["mount"]))
        return out[:8]

    def _has_zram(self) -> bool:
        try:
            return any("zram" in line.split()[0] for line in
                       Path("/proc/swaps").read_text(errors="replace").splitlines()[1:])
        except (OSError, IndexError):
            return False

    def _gpu_name(self, g: dict) -> str:
        """Marketing-Namen einmalig cachen – Laden im Hintergrund, nie im Tick."""
        if not self._gpu_names_ready and not getattr(self, "_gpu_names_loading", False):
            self._gpu_names_loading = True
            from .util import AsyncTask
            task = AsyncTask(self._load_gpu_names)
            task.signals.done.connect(self._on_gpu_names_loaded)
            task.signals.error.connect(lambda _e: setattr(self, "_gpu_names_loading", False))
            self._gpu_task = task
            task.start()
        pci = str(g.get("pci_id", "")).lower()
        if pci in self._gpu_names:
            return self._gpu_names[pci]
        return f"Grafikkarte {g.get('card', '?')}"

    @staticmethod
    def _load_gpu_names() -> dict:
        names: dict[str, str] = {}
        try:
            from .util import run
            import re
            r = run(["lspci", "-nn"], timeout=10)
            if r.returncode == 0:
                for line in r.stdout.splitlines():
                    m = re.search(
                        r"\[([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\]\s*(?:\(rev\s+[\w.]+\))?\s*$",
                        line.strip())
                    if not m:
                        continue
                    body = line[:m.start()]
                    found = re.findall(r"\[([^\]]+)\]", body)
                    name = found[-1] if found else re.sub(
                        r"^[\da-fA-F:.]+\s+[^:]+:\s*", "", body).strip()
                    names[m.group(1).lower()] = name
        except Exception:  # noqa: BLE001
            pass  # Bewusster Fallback: GPU-Namen optional – es gilt der allgemeine Anzeigename
        return names

    def _on_gpu_names_loaded(self, names) -> None:
        self._gpu_names_loading = False
        self._gpu_names_ready = True
        if isinstance(names, dict):
            self._gpu_names.update(names)