# Kernwacht

**Die ruhige Wacht über den Systemkern.**

Kernwacht ist eine native Desktop-App für Linux (Qt 6) – entwickelt auf Fedora, lauffähig auf allen gängigen Distributionen mit systemd. Sie bündelt
die vier täglichen Systemaufgaben in einer klaren Oberfläche – ohne Electron,
ohne WebView und ohne dauerhaft laufenden Hintergrunddienst.

- **Updates** (Startseite) – prüft alle üblichen Update-Wege an einem Ort,
  parallel und im Hintergrund: Systempakete (DNF5), Flatpak-Apps und
  -Laufzeiten, Geräte-Firmware, global installierte npm- und Cargo-Werkzeuge
  sowie rustup-Toolchains. Auch eigenständige Apps wie Google Antigravity
  (automatische Aktualisierung ohne Passwort, wenn der Installationsordner
  dir gehört) sowie weitere Electron-Apps mit eigenem Update-Kanal und
  llama.cpp werden erkannt – Letztere mit klarer Anleitung zum manuellen
  Update. Gefundene AppImages werden als manuell zu prüfende Programme mit
  Pfad angezeigt. Alles ist frei auswählbar; mit Verlauf und Neustart-Hinweis.
- **Apps** – Installierte Programme öffnen, aktualisieren oder entfernen und
  neue Apps aus Flathub und den Fedora-Quellen entdecken.
- **Task-Manager** – Prozessor, Arbeitsspeicher und Speicherplatz als
  Glas-Karten; geöffnete Apps werden zu einer Zeile pro App gebündelt,
  Hintergrunddienste getrennt und durchsuchbar angezeigt.
- **Einstellungen** – Updates ohne wiederholte Passwortabfrage (sicher über
  Polkit), automatische Update-Prüfung, Design und Bewegung, Speicher
  aufräumen, Energieprofil und Autostart-Programme.

Kernwacht ist ein unabhängiges Open-Source-Projekt und steht in keiner
Verbindung zu Fedora, Red Hat oder dem KDE-Projekt.

## Voraussetzungen

- Linux mit **systemd** (der Hintergrund-Check läuft als systemd-User-Timer)
- Eine der unten gelisteten Distributionen (oder eine andere mit Flatpak)
- Python 3.11 oder neuer
- PySide6 (Qt 6) – entweder systemweit oder im lokalen App-Verzeichnis
  (install.sh richtet bei Bedarf ein Venv mit pip ein)

## Unterstützte Distributionen

Kernwacht erkennt die Distribution automatisch über `/etc/os-release`
und nutzt den passenden Paketmanager:

| Distribution | System-Update-Prüfung | Update-Installation |
|---|---|---|
| Fedora / RHEL / Rocky u. a. (DNF5) | ✅ voll | ✅ voll (Helfer) |
| Debian / Ubuntu und Derivate (apt) | ✅ voll | ✅ voll (Helfer) |
| Arch Linux / Manjaro u. a. (pacman) | ✅ voll (`checkupdates` aus `pacman-contrib`) | ✅ voll (`-Syu`) |
| openSUSE / SLES (zypper) | ✅ voll | ✅ voll (Helfer) |
| andere mit systemd + Flatpak | Flatpak, Firmware, Werkzeuge, eigenständige Apps | wie links |

Entwicklung und der Haupttest laufen auf Fedora; die anderen
Distributionen sind durch Parser-Tests und die Ubuntu-CI abgesichert.
Die App-Suche im Bereich „Apps“ (Fedora-Paketquellen) ist Fedora-first –
Flathub-Suche und Flatpak-Verwaltung funktionieren überall.

Die App installiert sich benutzerlokal. Nur der optionale Root-Helper für
Systemänderungen wird einmalig mit `sudo` an die Systempfade kopiert.

## Installation

```bash
# Repository klonen (URL aus dem Code-Menü des Repositories) und starten
git clone <repository-url> kernwacht
cd kernwacht
./install.sh
```

`install.sh` kopiert die App nach `~/.local/share/kernwacht/`, legt den
Starter `~/.local/bin/kernwacht` an und registriert Desktop-Eintrag und Icon.
Fehlt PySide6 auf dem System, wird automatisch ein lokales App-Venv unter
`~/.local/share/kernwacht/.venv/` eingerichtet.

Optional kannst du PySide6 auch systemweit installieren
(dann startet Kernwacht ohne Venv):

```bash
# Fedora
sudo dnf install python3-PySide6
# Debian/Ubuntu (PySide6 kommt danach per pip ins Venv)
sudo apt install python3-venv python3-pip libegl1 libgl1
# Arch Linux
sudo pacman -S pyside6
# openSUSE
sudo zypper install python3-PySide6   # falls verfügbar, sonst Venv-Weg
```

Danach starten über das Anwendungsmenü oder im Terminal:

```bash
kernwacht
```

### Root-Helper an die Systempfade installieren (empfohlen)

Damit die Rechte sauber getrennt sind und die Passwortfrei-Option für Updates
funktioniert, den Helper einmalig installieren:

```bash
sudo install -m 0755 ~/.local/share/kernwacht/kernwacht-helper /usr/libexec/kernwacht-helper
sudo install -m 0755 ~/.local/share/kernwacht/kernwacht-helper-update /usr/libexec/kernwacht-helper-update
sudo install -m 0755 ~/.local/share/kernwacht/kernwacht-helper-manage /usr/libexec/kernwacht-helper-manage
sudo install -m 0755 ~/.local/share/kernwacht/kernwacht-helper-configure /usr/libexec/kernwacht-helper-configure
sudo install -m 0644 ~/.local/share/kernwacht/org.kernwacht.policy /usr/share/polkit-1/actions/org.kernwacht.policy
```

Ohne diesen Schritt funktioniert die App ebenfalls mit der benutzerlokalen
Helper-Kopie – die Passwortabfrage erscheint dann nur öfter.

### Entfernen

```bash
./uninstall.sh
```

Die App-Dateien werden entfernt. Einstellungen und Update-Verlauf unter
`~/.local/state/kernwacht/` bleiben erhalten und können bei Bedarf manuell
gelöscht werden.

## Sicherheit

- **Keine gespeicherten Passwörter.** Schreibende Systemvorgänge laufen
  ausschließlich über einen einzigen, streng validierenden Helper
  (`kernwacht-helper`) per `pkexec`. Es gibt nur feste Subkommandos; jede
  Argumentliste wird vorher geprüft (Paketnamen, App-Kennungen,
  Benutzernamen). Abgedeckt durch `tests/test_helper_security.py`.
- **Drei getrennte Polkit-Aktionen:**
  `org.kernwacht.update` (Updates),
  `org.kernwacht.manage` (Verwalten – fragt immer),
  `org.kernwacht.configure-policy` (Einstellung ändern – fragt immer).
  Jeder Aktion ist ein eigenes Starter-Skript zugeordnet, das nur
  Subkommandos seiner Kategorie durchlässt.
- **Passwortfrei nur für Updates.** Der Schalter in den Einstellungen
  schreibt nach einmaliger Admin-Freigabe genau eine Regel nach
  `/etc/polkit-1/rules.d/50-kernwacht-updates.rules`: ausschließlich
  `org.kernwacht.update`, ausschließlich für den eingerichteten Benutzer und
  ausschließlich in der Gruppe `wheel`.
- **Schutzliste kritischer Pakete** (Systemkern, Desktop, Init-System usw.).
  Die Deinstallation wird verweigert, wenn geschützte Pakete im Ziel sind.
- **Lesende Vorgänge ohne Root.** Autostart-Umschalter schreiben nur
  Benutzer-Overrides nach `~/.config/autostart/`.
- **Keine Telemetrie.** Kernwacht sendet keine Nutzungsdaten. Netzwerkzugriffe
  entstehen nur durch die Update-Prüfung und Paketverwaltung (DNF5, Flatpak,
  fwupd, npm, Cargo/crates.io und rustup).

Sicherheitslücken bitte nicht öffentlich als Issue melden, sondern über die
GitHub Security Advisories des Projekts. Details stehen in
[SECURITY.md](SECURITY.md).

## Was Kernwacht bei Updates prüft

- **Deine Apps** – Flatpak-Apps (Benutzer und System) sowie als App erkannte
  Systempakete.
- **Flatpak-Laufzeiten** – gemeinsame Bausteine wie Grafiktreiber und Designs;
  sie lassen sich einzeln oder gesammelt aktualisieren.
- **System & Sicherheit** – Systempakete deiner Distribution (DNF5, apt,
  pacman oder zypper); Sicherheitshinweise werden hervorgehoben. Dafür
  fragt das System nach dem Administratorpasswort.
- **Eigenständige Apps** – Google Antigravity wird gegen den offiziellen
  Downloadserver geprüft und (wenn der Ordner dir gehört) direkt ohne
  Passwort aktualisiert. Weitere Electron-Apps mit eigenem Update-Kanal
  aktualisiert Kernwacht ebenfalls selbst aus dem offiziellen Archiv:
  OpenWhispr über den gesicherten Helper (Bereitstellung + Austausch nach
  `/opt/OpenWhispr`), andere beschreibbare Apps direkt. llama.cpp wird in
  der neuen Fassung neu gebaut und installiert. Nur wenn ein Programm kein
  nutzbares Update-Archiv anbietet, erklärt Kernwacht den manuellen Weg.
- **Werkzeuge & Entwicklung** – global installierte npm-Pakete, mit Cargo
  installierte Werkzeuge und rustup-Toolchains. Sie werden ohne Passwort im
  Benutzerordner aktualisiert; Cargo-Versionen werden mit crates.io
  abgeglichen.
- **AppImages** – mit `.zsync`-Datei aktualisiert Kernwacht sie selbst
  (nur geänderte Teile werden geladen). Ohne `.zsync` gibt es keinen
  Update-Kanal; dann erklärt Kernwacht den Weg über die App selbst. Es
  werden keine Updates erfunden.
- Fehlt ein optionales Werkzeug (z. B. npm oder rustup), wird es übersprungen
  und in der Oberfläche genannt. Ein Fehler in einer Quelle blockiert die
  anderen Quellen nicht.

## Icons

Kernwacht löst App-Symbole aus den installierten Icon-Themes auf, inklusive
Flatpak-Kennungen, Laufzeit-Refs und Desktop-Verknüpfungen. Fehlt ein
passendes Bild, erscheint ein generisches Symbol oder ein farbiges
Anfangsbuchstaben-Badge – nie eine leere Fläche. Nach Theme- oder
App-Installationen wird der Icon-Cache automatisch erneuert.

## Leistung

- Alle blockierenden Arbeiten (Prüfung, Icon-Index, Verlauf, Scan,
  Speichergrößen) laufen im Hintergrund – die Oberfläche bleibt flüssig.
- Der Monitor misst nur im Task-Manager bei sichtbarem Fenster (mindestens
  1,5 s Abstand), sonst 0 % CPU.
- Alle Befehle laufen mit `LC_ALL=C.UTF-8`, damit deutsche Systemsprachen die
  Auswertung nicht brechen. DNF5 wird per `--json` gelesen, mit getestetem
  Text-Fallback.
- Glas-Flächen: echte Hintergrund-Unschärfe nur auf Sidebar, Sheets und Toast
  (Qt 6 `MultiEffect`, konstante Stärke 32); Listenkarten nutzen ein
  performantes transluzentes Fill.

## Entwicklung und Tests

```bash
python3 -m venv .venv
.venv/bin/pip install PySide6-Essentials pytest
PYTHONPATH=src .venv/bin/python -m pytest tests/ -v
```

Headless-Start ohne Bildschirm (gut für CI und Smoke-Tests):

```bash
QT_QPA_PLATFORM=offscreen QQC2_STYLE=Basic PYTHONPATH=src \
  .venv/bin/python -m kernwacht
```

Direkt aus dem Projekt starten:

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src .venv/bin/python -m kernwacht
```

### Projektstruktur

```text
src/kernwacht/
  backend/        Dienste für Updates, Apps, Monitor, Einstellungen, Polkit
  data/           Helper, Polkit-Aktion, Desktop-Eintrag, Icon, Oneshot-Check
  qml/            Oberfläche (Main.qml, Views, Komponenten, Theme)
tests/            Parser-, Sicherheits-, Backend- und QML-Tests
install.sh        Benutzerlokale Installation
uninstall.sh      Entfernen der App
```

## Beitragen

Beiträge sind willkommen. Bitte zuerst
[CONTRIBUTING.md](CONTRIBUTING.md) lesen. Kleine, klar abgegrenzte Änderungen
mit Tests haben die besten Chancen auf eine schnelle Übernahme.

## Lizenz

Veröffentlicht unter der [MIT-Lizenz](LICENSE).

Copyright (c) 2026 Kernwacht Contributors.
