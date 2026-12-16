#!/usr/bin/env bash
# Kernwacht installieren (benutzer-lokal, keine Root-Rechte nötig).
#
#   Installation:  ~/.local/share/kernwacht/  (App + Daten)
#                  ~/.local/bin/kernwacht    (Starter)
#                  ~/.local/share/applications/kernwacht.desktop
#                  ~/.local/share/icons/hicolor/scalable/apps/kernwacht.svg
#
# Entfernen: ./uninstall.sh
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/.local/share/kernwacht"
BIN_DIR="$HOME/.local/bin"
DESKTOP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
PKG_SRC="$SRC/src/kernwacht"

echo "Kernwacht wird installiert …"

# Distribution anzeigen + systemd-Hinweis (Kernwacht läuft auf jeder
# systemd-Distribution: Fedora, Debian/Ubuntu, Arch, openSUSE, ...)
if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release 2>/dev/null || true
  [[ -n "${PRETTY_NAME:-}" ]] && echo "Distribution: $PRETTY_NAME"
fi
if ! command -v systemctl >/dev/null 2>&1; then
  echo "Hinweis: Kernwacht braucht systemd für den Hintergrund-Check. Ohne systemd läuft nur die Oberfläche." >&2
fi

# 1) App-Kopie (das vorhandene .venv bleibt erhalten – schnell und offline-tauglich)
mkdir -p "$APP_DIR"
rm -rf "$APP_DIR/kernwacht"
cp -a "$PKG_SRC" "$APP_DIR/kernwacht"
# Daten-Skripte auch flach, damit Helper-Suche und Timer sie finden
install -m 0755 "$PKG_SRC/data/kernwacht-helper" "$APP_DIR/kernwacht-helper"
install -m 0755 "$PKG_SRC/data/kernwacht-helper-update" "$APP_DIR/kernwacht-helper-update"
install -m 0755 "$PKG_SRC/data/kernwacht-helper-manage" "$APP_DIR/kernwacht-helper-manage"
install -m 0755 "$PKG_SRC/data/kernwacht-helper-configure" "$APP_DIR/kernwacht-helper-configure"
install -m 0755 "$PKG_SRC/data/kernwacht-check.py" "$APP_DIR/kernwacht-check.py"
install -m 0755 "$PKG_SRC/data/kernwacht-standalone-update.py" "$APP_DIR/kernwacht-standalone-update.py"
install -m 0644 "$PKG_SRC/data/main-launcher.py" "$APP_DIR/main-launcher.py"
install -m 0644 "$PKG_SRC/data/kernwacht.svg" "$APP_DIR/kernwacht.svg"
install -m 0644 "$PKG_SRC/data/org.kernwacht.policy" "$APP_DIR/org.kernwacht.policy"

# 2) Python-Laufzeit prüfen (System-PySide6 oder lokales App-Venv)
PY_BIN="/usr/bin/python3"
if ! "$PY_BIN" -c "import PySide6.QtQml" >/dev/null 2>&1; then
  VENV_DIR="$APP_DIR/.venv"
  if [[ ! -x "$VENV_DIR/bin/python" ]] || ! "$VENV_DIR/bin/python" -c "import PySide6.QtQml" >/dev/null 2>&1; then
    echo "System-PySide6 fehlt – richte lokales App-Venv ein …"
    if ! "$PY_BIN" -m venv --system-site-packages "$VENV_DIR" 2>/dev/null; then
      echo "Fehler: Das Python-Venv (abgeschottete Python-Umgebung) konnte nicht angelegt werden." >&2
      echo "Bitte installiere die Python-Werkzeuge deiner Distribution nach und starte erneut:" >&2
      echo "  Debian/Ubuntu: sudo apt install python3-venv python3-pip" >&2
      echo "  Arch Linux:    sudo pacman -S python" >&2
      echo "  openSUSE:      sudo zypper install python3" >&2
      echo "  Fedora:        sudo dnf install python3" >&2
      exit 1
    fi
    "$VENV_DIR/bin/pip" install --quiet PySide6-Essentials
  fi
fi

# 3) Starter-Kommando kernwacht
mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/kernwacht" <<'LAUNCH'
#!/usr/bin/env bash
# Starter für Kernwacht (Qt/QML-Style auf Basic fixieren)
export QQC2_STYLE="${QQC2_STYLE:-Basic}"
export QT_QUICK_CONTROLS_STYLE="${QT_QUICK_CONTROLS_STYLE:-Basic}"
APP_DIR="$HOME/.local/share/kernwacht"
if /usr/bin/python3 -c "import PySide6.QtQml" >/dev/null 2>&1; then
  exec /usr/bin/python3 -X utf8 "$APP_DIR/main-launcher.py" "$@"
elif [[ -x "$APP_DIR/.venv/bin/python" ]]; then
  exec "$APP_DIR/.venv/bin/python" -X utf8 "$APP_DIR/main-launcher.py" "$@"
else
  echo "Fehler: PySide6 nicht gefunden. Bitte PySide6 installieren oder ./install.sh erneut ausführen." >&2
  exit 1
fi
LAUNCH
chmod 0755 "$BIN_DIR/kernwacht"

# 4) Icon
mkdir -p "$ICON_DIR"
install -m 0644 "$APP_DIR/kernwacht.svg" "$ICON_DIR/kernwacht.svg"

# 5) Desktop-Eintrag mit absolutem Exec-Pfad
mkdir -p "$DESKTOP_DIR"
cat > "$DESKTOP_DIR/kernwacht.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Kernwacht
GenericName=Updates, Apps & Task-Manager
Comment=Updates prüfen und installieren, Apps verwalten, laufende Programme im Blick
Exec=$BIN_DIR/kernwacht
Icon=kernwacht
Terminal=false
Categories=System;
Keywords=Update;Aktualisierung;Apps;Task-Manager;Kernwacht;
StartupNotify=true
DESKTOP

command -v update-desktop-database >/dev/null 2>&1 \
    && update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 \
    && gtk-update-icon-cache -f "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true

echo
echo "Fertig. Start mit:"
echo "  - Anwendungsmenü: „Kernwacht“"
echo "  - Terminal:         kernwacht"
echo
echo "Einmalig für die beste Sicherheit (Helper + Rechte an die Systempfade):"
echo "  sudo install -m 0755 ~/.local/share/kernwacht/kernwacht-helper /usr/libexec/kernwacht-helper && sudo install -m 0755 ~/.local/share/kernwacht/kernwacht-helper-update /usr/libexec/kernwacht-helper-update && sudo install -m 0755 ~/.local/share/kernwacht/kernwacht-helper-manage /usr/libexec/kernwacht-helper-manage && sudo install -m 0755 ~/.local/share/kernwacht/kernwacht-helper-configure /usr/libexec/kernwacht-helper-configure && sudo install -m 0644 ~/.local/share/kernwacht/org.kernwacht.policy /usr/share/polkit-1/actions/org.kernwacht.policy"
echo "(Ohne diesen Schritt funktioniert alles – die Passwort-Abfrage kommt dann nur öfter.)"
