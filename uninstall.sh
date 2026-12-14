#!/usr/bin/env bash
# Kernwacht entfernen. App-Dateien gehen weg, deine Einstellungen und
# der Update-Verlauf (~/.local/state/kernwacht) BLEIBEN erhalten.
set -euo pipefail

APP_DIR="$HOME/.local/share/kernwacht"
BIN_DIR="$HOME/.local/bin"

echo "Kernwacht wird entfernt …"

# Hintergrund-Timer erst abschalten, dann löschen
systemctl --user disable --now kernwacht-check.timer >/dev/null 2>&1 || true
rm -f "$HOME/.config/systemd/user/kernwacht-check.service" \
      "$HOME/.config/systemd/user/kernwacht-check.timer"
systemctl --user daemon-reload >/dev/null 2>&1 || true

# Laufende Instanzen sauber beenden
pkill -f "main-launcher.py" >/dev/null 2>&1 || true

rm -rf "$APP_DIR"
rm -f "$BIN_DIR/kernwacht"
rm -f "$HOME/.local/share/applications/kernwacht.desktop"
rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/kernwacht.svg"
command -v update-desktop-database >/dev/null 2>&1 \
    && update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 \
    && gtk-update-icon-cache -f "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true

echo
echo "Entfernt. Verblieben (auf Wunsch selbst löschen):"
echo "  ~/.local/state/kernwacht/   (Einstellungen + Update-Verlauf)"
echo
echo "Falls der Root-Helper einmal installiert wurde, entfernen mit:"
echo "  sudo rm -f /usr/libexec/kernwacht-helper /usr/libexec/kernwacht-helper-update /usr/libexec/kernwacht-helper-manage /usr/libexec/kernwacht-helper-configure /usr/share/polkit-1/actions/org.kernwacht.policy /etc/polkit-1/rules.d/50-kernwacht-updates.rules"
