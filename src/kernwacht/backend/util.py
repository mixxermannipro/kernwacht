"""Gemeinsame Helfer: Pfade, sichere Subprocess-Aufrufe, Async-Tasks."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

try:
    from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal, Slot
    _HAS_QT = True
except ImportError:  # pragma: no cover – CLI/Timer ohne PySide6
    _HAS_QT = False

    class _DummySignal:
        def __init__(self, *_a, **_kw):
            pass

        def emit(self, *_a, **_kw):
            pass

        def connect(self, *_a, **_kw):
            pass

    class QObject:  # type: ignore[no-redef]
        def __init__(self, parent=None):
            pass

    class QRunnable:  # type: ignore[no-redef]
        def setAutoDelete(self, _v):
            pass

    class QThreadPool:  # type: ignore[no-redef]
        @staticmethod
        def globalInstance():
            return None

    def Signal(*_a, **_kw):  # type: ignore[no-redef]
        return _DummySignal()

    def Slot(*_a, **_kw):  # type: ignore[no-redef]
        return lambda fn: fn

    def Property(*_a, **_kw):  # type: ignore[no-redef]
        return lambda fn: fn

APP_ID = "kernwacht"
APP_NAME = "Kernwacht"

HOME = Path.home()
DATA_DIR = HOME / ".local" / "share" / "kernwacht"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local" / "state")) / "kernwacht"
CONFIG_FILE = STATE_DIR / "config.json"
UPDATE_LOG = STATE_DIR / "updates.jsonl"
LAST_CHECK_FILE = STATE_DIR / "last-check.json"

# Kritische Pakete, die niemals deinstalliert werden dürfen.
PROTECTED_PACKAGES = [
    "systemd", "kernel", "kernel-core", "kernel-modules", "kernel-modules-core",
    "glibc", "dnf5", "dnf5-plugins", "rpm", "plasma-desktop", "plasma-workspace",
    "sddm", "NetworkManager", "polkit", "sudo", "bash", "kwin", "kwin-wayland",
    "wayland", "xorg-x11-server", "mesa-dri-drivers", "mesa-vulkan-drivers",
    "grub2-common", "grub2-tools", "fwupd", "flatpak", "qt6-qtbase",
    "systemd-libs", "systemd-udev", "audit", "selinux-policy-targeted",
]

_PKG_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_NPM_PACKAGE_RE = re.compile(r"^(?:@[A-Za-z0-9][A-Za-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]*$")
_CARGO_CRATE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_RUSTUP_TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def to_py(obj):
    """Macht aus QML-Werten (dict/list/JS-Objekte) normales Python."""
    if isinstance(obj, dict):
        return {str(k): to_py(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_py(v) for v in obj]
    return obj


def valid_pkg_name(name: str) -> bool:
    """Streng: nur erlaubte Zeichen, keine Shell-Metazeichen, keine Pfade."""
    return bool(_PKG_NAME_RE.match(name)) and ".." not in name and "/" not in name


def valid_npm_package(name: str) -> bool:
    """npm-Paketname inkl. optionalem @scope/, ohne Optionen oder Pfadtricks."""
    return (isinstance(name, str) and len(name) <= 214 and ".." not in name
            and bool(_NPM_PACKAGE_RE.match(name)))


def valid_cargo_crate(name: str) -> bool:
    """Cargo-Crate-Name: Buchstaben, Ziffern, Bindestrich, Unterstrich."""
    return isinstance(name, str) and bool(_CARGO_CRATE_RE.match(name))


def valid_rustup_target(name: str) -> bool:
    """rustup-Ziel/Toolchain oder das feste Kommando 'rustup'."""
    return isinstance(name, str) and bool(_RUSTUP_TARGET_RE.match(name))


def valid_flatpak_ref(ref: str) -> bool:
    """Flatpak-Refs: app/id mit optionalen Pfad-Teilen (Branch), nur sichere Zeichen."""
    return bool(re.match(
        r"^$|^[A-Za-z0-9][A-Za-z0-9._-]*(\.[A-Za-z0-9._-]+)*(/[A-Za-z0-9._-]+)*$", ref))


_PM_FAMILIES = (
    ("apt", {"debian", "ubuntu", "mint", "pop", "elementary", "neon", "kubuntu",
             "xubuntu", "lubuntu", "zorin", "mx"}),
    ("pacman", {"arch", "manjaro", "endeavouros", "garuda", "cachyos", "artix"}),
    ("zypper", {"opensuse", "opensuse-leap", "opensuse-tumbleweed", "sles",
                "sled", "suse"}),
    ("dnf", {"fedora", "rhel", "centos", "rocky", "almalinux", "alma", "ol", "amzn"}),
)

PM_LABELS = {
    "dnf": "Fedora",
    "apt": "Debian/Ubuntu",
    "pacman": "Arch Linux",
    "zypper": "openSUSE",
    "unknown": "deinem System",
}


def parse_os_release(text: str) -> dict:
    """Liest KEY=VALUE-Zeilen aus /etc/os-release (ohne Auswertung)."""
    data: dict[str, str] = {}
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, value = s.split("=", 1)
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def distro_family_from_os_release(text: str) -> str:
    """Ordnet os-release-Text einer Paketmanager-Familie zu.

    Rückgabe: "dnf" | "apt" | "pacman" | "zypper" | "unknown".
    Geprüft werden ID und ID_LIKE (z. B. Ubuntu mit ID_LIKE=debian).
    """
    info = parse_os_release(text)
    tokens: list[str] = []
    for key in ("ID", "ID_LIKE"):
        tokens += [tok.lower() for tok in info.get(key, "").split()]
    for family, names in _PM_FAMILIES:
        if any(tok in names for tok in tokens):
            return family
    return "unknown"


def _read_os_release() -> dict:
    try:
        return parse_os_release(
            Path("/etc/os-release").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def distro_family() -> str:
    """Paketmanager-Familie dieser Distribution (siehe distro_family_from_os_release)."""
    return distro_family_from_os_release(
        Path("/etc/os-release").read_text(encoding="utf-8", errors="replace")
    ) if Path("/etc/os-release").is_file() else "unknown"


def distro_pretty_name() -> str:
    """Anzeigename der Distribution (PRETTY_NAME aus /etc/os-release)."""
    return _read_os_release().get("PRETTY_NAME") or "Linux"


def system_pm_label() -> str:
    """Freundlicher Name der Paketquelle für Fehlermeldungen."""
    return PM_LABELS.get(distro_family(), "deinem System")


def run(cmd: list[str], timeout: int = 120, cwd: str | None = None,
        env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Subprocess OHNE Shell (keine Injection möglich).

    Immer mit LC_ALL=C.UTF-8, damit deutsche System-Locales niemals die
    Ausgabesprache wechseln und Parser brechen. Zeitüberschreitungen und
    fehlende Programme werden als CompletedProcess (124/127) zurückgegeben
    statt als Ausnahme – Aufrufer prüfen den Rückgabecode.
    """
    run_env = os.environ.copy()
    run_env["LC_ALL"] = "C.UTF-8"
    run_env["LANG"] = "C.UTF-8"
    if env is not None:
        run_env.update(env)
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            cwd=cwd, env=run_env, check=False, errors="replace",
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            cmd, 124, stdout="", stderr="Zeitüberschreitung – der Vorgang hat zu lange gedauert.")
    except OSError as exc:
        return subprocess.CompletedProcess(
            cmd, 127, stdout="", stderr=f"Programm nicht gefunden: {exc.filename or cmd[0] if cmd else ''}")


def translate_error(text: str, code: int | None = None) -> str:
    """Übersetzt technische Fehler in klare, handlungsorientierte deutsche Sätze."""
    t = (text or "").lower()
    if code in (126, 127) or "pkexec" in t or "authentication" in t or "nicht authentifiziert" in t:
        return ("Die Passwort-Abfrage wurde abgebrochen oder war nicht erfolgreich. "
                "Bitte versuche es erneut und gib dein Passwort im Dialog ein.")
    if any(k in t for k in ("another process", "already running", "lock", "wird bereits ausgeführt",
                             "another instance", "busy")) and "dnf" in t or "another process is running" in t:
        return ("Ein anderer Vorgang läuft gerade noch. Bitte warte kurz und versuche es dann erneut.")
    if any(k in t for k in ("name or service not known", "temporary failure", "network is unreachable",
                             "couldn't resolve", "failed to connect", "connection refused",
                             "no internet", "networkmanager", "timeout", "timed out", "zeitüberschreitung")):
        if "zeit" in t or "timeout" in t or "timed out" in t:
            return ("Die Prüfung hat zu lange gedauert. Bitte prüfe deine Internetverbindung "
                    "und versuche es erneut.")
        return ("Keine Internetverbindung gefunden. Bitte prüfe deine Verbindung und versuche es erneut.")
    if code == 124:
        return ("Die Prüfung hat zu lange gedauert. Bitte prüfe deine Internetverbindung "
                "und versuche es erneut.")
    if code == 127:
        return "Ein nötiges Programm wurde auf diesem System nicht gefunden."
    return "Etwas ist schiefgelaufen. Bitte versuche es erneut – die Details stehen unter „Details anzeigen“."


def which(name: str) -> str | None:
    return shutil.which(name)


def tool_binary(name: str) -> str | None:
    """Findet Benutzerwerkzeuge auch dann, wenn der Desktop-PATH sie nicht enthält."""
    found = which(name)
    if found:
        return found
    for folder in (HOME / ".local/bin", HOME / ".local/node/bin", HOME / ".cargo/bin"):
        p = folder / name
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def ensure_dirs() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)


def load_json(path: Path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default if default is not None else {}
    except (OSError, ValueError):
        # Korrupte Datei (z. B. nach Stromausfall): sichern, nicht blind löschen.
        try:
            if path.is_file():
                import time
                backup = path.with_suffix(path.suffix + f".corrupt-{int(time.time())}")
                path.rename(backup)
        except OSError:
            pass
        return default if default is not None else {}


def save_json(path: Path, data) -> None:
    ensure_dirs()
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    tmp.replace(path)


def append_update_log(entry: dict) -> None:
    ensure_dirs()
    import time
    entry.setdefault("ts", int(time.time()))
    with open(UPDATE_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def human_bytes(n) -> str:
    """Menschenlesbare Größe auf Deutsch."""
    if n is None:
        return "–"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(n)} B"
            return f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return f"{n:.1f} TB"


class _TaskSignals(QObject):
    done = Signal(object)
    error = Signal(str)


class AsyncTask:
    """Führt eine blockierende Funktion in QThreadPool aus, meldet Ergebnis per Signal."""

    def __init__(self, fn):
        self._fn = fn
        self.signals = _TaskSignals()

    def start(self) -> None:
        task = _Runnable(self._fn, self.signals)
        QThreadPool.globalInstance().start(task)


class _Runnable(QRunnable):
    def __init__(self, fn, signals):
        super().__init__()
        self._fn = fn
        self._signals = signals
        self.setAutoDelete(True)

    def run(self):
        # Beim Herunterfahren kann das Ziel-Signal schon zerstört sein –
        # dann still verwerfen, nie crashen.
        try:
            result = self._fn()
        except Exception as exc:  # noqa: BLE001 – UI darf nie abstürzen
            try:
                self._signals.error.emit(f"{type(exc).__name__}: {exc}")
            except RuntimeError:
                pass
            return
        try:
            self._signals.done.emit(result)
        except RuntimeError:
            pass