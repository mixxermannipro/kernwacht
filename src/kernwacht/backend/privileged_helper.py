"""Zentraler, streng validierter Zugang zu Root-Aktionen via pkexec.

Es gibt GENAU eine Whitelist von Subkommandos. Es wird niemals eine Shell
gestartet und keine freie Befehlszeile durchgereicht. Alle Argumente werden
vorab validiert (Paketnamen, Flatpak-Refs, Benutzernamen).

Polkit-Trennung (drei Aktionen, drei Starter-Skripte mit festem exec.path):
  org.kernwacht.update           -> kernwacht-helper-update
  org.kernwacht.manage           -> kernwacht-helper-manage
  org.kernwacht.configure-policy -> kernwacht-helper-configure
Jeder Starter setzt eine Umgebungsvariable, die der Haupthelper prüft, und
lässt nur die Subkommandos seiner Kategorie durch. Die Passwortfrei-Regel
(/etc/polkit-1/rules.d/50-kernwacht-updates.rules) gewährt YES deshalb
ausschließlich für die Update-Aktion.
"""
from __future__ import annotations

import getpass
import pwd
import re
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Property, Signal, Slot

from .util import HOME, valid_flatpak_ref, valid_pkg_name

# Pfade zum Helper (Systempfad hat Vorrang, dann Benutzer-Installation, dann Repo)
_HELPER_DIRS = [
    Path("/usr/libexec"),
    Path("/usr/local/libexec"),
    Path.home() / ".local" / "share" / "kernwacht",
    Path(__file__).resolve().parent.parent / "data",
]

UPDATE_ACTIONS = {"dnf-upgrade", "flatpak-upgrade-system", "flatpak-update-one-system",
                  "fwupd-update", "fwupd-update-one", "openwhispr-install",
                  "apt-upgrade", "pacman-upgrade", "zypper-upgrade"}
MANAGE_ACTIONS = {"dnf-install", "dnf-remove", "dnf-autoremove", "dnf-clean-packages",
                  "journal-vacuum", "service-restart", "reboot"}
CONFIGURE_ACTIONS = {"configure-passwordless"}

STARTER_FOR_ACTION = {
    **{a: "kernwacht-helper-update" for a in UPDATE_ACTIONS},
    **{a: "kernwacht-helper-manage" for a in MANAGE_ACTIONS},
    **{a: "kernwacht-helper-configure" for a in CONFIGURE_ACTIONS},
}

POLKIT_RULE_PATH = Path("/etc/polkit-1/rules.d/50-kernwacht-updates.rules")
_USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
_FWUPD_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def valid_username(name: str) -> bool:
    return bool(_USERNAME_RE.match(name or ""))


def current_username() -> str:
    try:
        return pwd.getpwuid(__import__("os").getuid()).pw_name
    except Exception:  # noqa: BLE001
        return getpass.getuser()


def passwordless_rule_content(username: str) -> str | None:
    """Erzeugt den exakten Inhalt der Passwortfrei-Regel – oder None bei ungültigem Namen."""
    if not valid_username(username):
        return None
    return (
        "// Kernwacht: Updates ohne Passwortabfrage (nur für diesen Benutzer)\n"
        "polkit.addRule(function(action, subject) {\n"
        f'    if (action.id == "org.kernwacht.update" && subject.user == "{username}" '
        '&& subject.isInGroup("wheel")) {\n'
        "        return polkit.Result.YES;\n"
        "    }\n"
        "});\n"
    )


def passwordless_enabled(username: str | None = None) -> bool:
    """Prüft den ECHTEN Systemzustand: existiert die gültige Regel für diesen Benutzer?

    Darf niemals werfen (diese Funktion hängt an einer QML-Property):
    Auf manchen Systemen ist /etc/polkit-1/rules.d für Benutzer gesperrt
    (PermissionError schon beim Prüfen der Datei) – dann gilt „aus“.
    """
    try:
        user = username or current_username()
        expected = passwordless_rule_content(user)
        if expected is None:
            return False
        try:
            return POLKIT_RULE_PATH.read_text(encoding="utf-8") == expected
        except OSError:
            return False
    except Exception:  # noqa: BLE001
        return False


def _no_args(args):
    return len(args) == 0


def _pkgs(args):
    return 1 <= len(args) <= 200 and all(valid_pkg_name(a) for a in args)


def _pkgs_optional(args):
    return len(args) <= 200 and all(valid_pkg_name(a) for a in args)


def _flatpak_refs(args):
    return 1 <= len(args) <= 50 and all(valid_flatpak_ref(a) for a in args)


def _unit_name(args):
    return len(args) == 1 and bool(re.match(r"^[A-Za-z0-9@._:-]+\.(service|socket|timer)$", args[0]))


def _fwupd_id(args):
    return len(args) == 1 and bool(_FWUPD_ID_RE.match(args[0]))


def _configure_args(args):
    return (len(args) == 2 and args[0] in ("enable", "disable") and valid_username(args[1]))


_OPENWHISPR_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


def _openwhispr_version(args):
    """Nur eine schlichte Versionsnummer; Ziel und Staging-Pfad sind fest verdrahtet."""
    return len(args) == 1 and len(args[0]) <= 32 and bool(_OPENWHISPR_VERSION_RE.match(args[0]))


WHITELIST: dict[str, tuple] = {
    "dnf-upgrade": (_pkgs_optional, 0, 200),
    "dnf-install": (_pkgs, 1, 20),
    "dnf-remove": (_pkgs, 1, 50),
    "dnf-autoremove": (_no_args, 0, 0),
    "dnf-clean-packages": (_no_args, 0, 0),
    "flatpak-upgrade-system": (_no_args, 0, 0),
    "flatpak-update-one-system": (_flatpak_refs, 1, 1),
    "fwupd-update": (_no_args, 0, 0),
    "fwupd-update-one": (_fwupd_id, 1, 1),
    "openwhispr-install": (_openwhispr_version, 1, 1),
    "apt-upgrade": (_pkgs, 1, 200),
    "pacman-upgrade": (_no_args, 0, 0),
    "zypper-upgrade": (_pkgs, 1, 200),
    "journal-vacuum": (_no_args, 0, 0),
    "service-restart": (_unit_name, 1, 1),
    "reboot": (_no_args, 0, 0),
    "configure-passwordless": (_configure_args, 2, 2),
}


def _find_in_dirs(filename: str) -> Path | None:
    for d in _HELPER_DIRS:
        p = d / filename
        if p.exists():
            return p
    return None


def helper_path() -> Path | None:
    """Haupthelper-Skript (Dispatch-Tabelle)."""
    return _find_in_dirs("kernwacht-helper")


# Rückwärtskompatibel für Tests/Altaufrufer: Liste der Kandidaten des Haupthelpers.
HELPER_CANDIDATES = [d / "kernwacht-helper" for d in _HELPER_DIRS]


def starter_path(subcommand: str) -> Path | None:
    """Starter-Skript (exec.path der Polkit-Aktion) für ein Subkommando."""
    name = STARTER_FOR_ACTION.get(subcommand)
    if not name:
        return None
    found = _find_in_dirs(name)
    if found is not None:
        return found
    # Fallback im Repo-Layout: data/ liegt neben backend/
    alt = Path(__file__).resolve().parent.parent / "data" / name
    return alt if alt.exists() else None


def build_argv(subcommand: str, args: list[str]) -> list[str] | None:
    """Gibt die pkexec-argv zurück oder None, wenn unzulässig."""
    rule = WHITELIST.get(subcommand)
    if not rule:
        return None
    check, lo, hi = rule
    args = list(args)
    if not (lo <= len(args) <= hi) or not check(args):
        return None
    starter = starter_path(subcommand)
    if starter is None:
        return None
    return ["pkexec", str(starter), subcommand, *args]


class PrivilegedRunner(QObject):
    """Führt einen Root-Schritt asynchron aus und streamt Logs an die UI."""
    started = Signal(str)          # Subkommando
    output = Signal(str)           # eine Textzeile
    finished = Signal(int, str)    # Exit-Code, Subkommando
    failedToStart = Signal(str)
    runningChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc: QProcess | None = None
        self._cmd_name = ""
        self._running = False

    def _get_running(self) -> bool:
        return self._running

    running = Property(bool, _get_running, notify=runningChanged)

    def _set_running(self, value: bool) -> None:
        if self._running != value:
            self._running = value
            self.runningChanged.emit(value)

    def isRunning(self) -> bool:
        return self._proc is not None and self._proc.state() != QProcess.NotRunning

    @Slot(result=bool)
    def helperAvailable(self) -> bool:
        return helper_path() is not None

    def start(self, subcommand: str, args: list[str] | None = None) -> bool:
        if self.isRunning():
            return False
        argv = build_argv(subcommand, args or [])
        if argv is None:
            self.finished.emit(2, subcommand)
            return False
        self._cmd_name = subcommand
        self._set_running(True)
        self.started.emit(subcommand)
        self._proc = QProcess(self)
        self._proc.setProgram(argv[0])
        self._proc.setArguments(argv[1:])
        self._proc.setProcessChannelMode(QProcess.MergedChannels)
        self._proc.readyReadStandardOutput.connect(self._on_output)
        self._proc.errorOccurred.connect(self._on_error)
        self._proc.finished.connect(self._on_finished)
        self._proc.start()  # asynchron – niemals blockierend auf den Start warten (würde die UI einfrieren)
        return True

    def _on_error(self, _err) -> None:
        if self._proc is not None and self._proc.state() == QProcess.NotRunning \
                and self._proc.error() == QProcess.FailedToStart:
            self.failedToStart.emit(
                "Die Passwort-Abfrage wurde abgebrochen oder ist nicht verfügbar.")
            self._set_running(False)
            self._proc = None

    def _on_output(self) -> None:
        if self._proc:
            chunk = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "replace")
            for line in chunk.splitlines():
                if line.strip():
                    self.output.emit(line)

    def _on_finished(self, code: int, _status) -> None:
        self._set_running(False)
        self.finished.emit(code, self._cmd_name)
        if self._proc:
            self._proc.deleteLater()
        self._proc = None
