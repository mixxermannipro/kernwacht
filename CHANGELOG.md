# Änderungsprotokoll

## 2.1.0 – 2026-12-16

Updates vollständig erfassen, Icons zuverlässig anzeigen und die Bedienung
für Einsteiger klarer machen.

- Update-Prüfung erfasst jetzt zusätzlich Flatpak-Laufzeiten (Runtimes),
  global installierte npm-Werkzeuge, Cargo-Installationen und rustup-
  Toolchains – jeweils getrennt auswählbar und ohne Administratorpasswort
  aktualisierbar (außer System-Flatpaks).
- AppImages in üblichen Benutzerordnern und aus Desktop-Startern werden
  gefunden und verständlich als manuell zu prüfende Programme erklärt.
- Fehlende optionale Werkzeuge werden sauber übersprungen und sichtbar
  ausgewiesen; Fehler einzelner Quellen blockieren die übrigen nicht.
- Neue Oberflächengruppen „Flatpak-Laufzeiten“, „Werkzeuge & Entwicklung“
  und „AppImages“ mit Erklärungen, Auswahlhilfen und Statusanzeige.
- Zuverlässigere Icons: Auflösung für Flatpak-Refs, Runtime-IDs,
  Desktop-Namen und CLI-Werkzeuge wie npm, Cargo, rustup und VS Code;
  generische Fallbacks statt leerer Flächen.
- Icon-Cache wird bei Theme- und Index-Wechsel geleert; App-Icon lädt nach
  App-Installationen und Designwechseln zuverlässig neu.
- Kleine Bedienhilfen in Apps- und Update-Ansicht (Mehrfachauswahl,
  geschützte Systemkomponenten, Passwort- und Auswahlhinweise).
- Tests für alle neuen Parser, Sicherheitsvalidatoren, Installationsschritte
  und Icon-Fallbacks (73 Tests).

## 2.0.0 – 2026-12-14

Erste öffentliche Version von Kernwacht.

- Vier Bereiche: Updates, Apps, Task-Manager und Einstellungen
- Update-Prüfung für DNF5, Flatpak und Geräte-Firmware
- App-Verwaltung inklusive Flathub-/Fedora-Suche und Deinstallationsvorschau
- Prozess- und Speicherübersicht mit gebündelten App-Gruppen
- Optionaler Passwortfrei-Modus für Updates über eine eng begrenzte
  Polkit-Regel
- Streng validierter Root-Helper mit drei getrennten Polkit-Aktionen
- Ruhige Qt-6/QML-Oberfläche mit Glas-Flächen, Hell-/Dunkelmodus und
  reduzierter Bewegung
- Ultraleichter Oneshot-Hintergrundcheck über einen systemd-User-Timer
- MIT-Lizenz und vollständige Testsuite
