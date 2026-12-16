# Änderungsprotokoll

## 2.2.0 – 2026-12-16

Eigenständige Apps werden erkannt und die Update-Prüfung wird deutlich
schneller.

- Google Antigravity wird jetzt erkannt: Kernwacht vergleicht den
  installierten Build mit der offiziellen Downloadseite und aktualisiert
  die App direkt (ohne Passwort, wenn der Installationsordner dir gehört) –
  mit Schutz gegen unsichere Archive und Rückroll-Möglichkeit.
- Weitere eigenständige Apps aktualisiert Kernwacht automatisch selbst:
  Electron-Apps (z. B. OpenWhispr) aus ihrem offiziellen Archiv – bei
  schreibgeschütztem Installationsordner über einen neuen, streng
  geprüften Helfer-Schritt (`openwhispr-install`: feste Version, feste
  Pfade, Austausch mit Rückrolle, kein Entpacken als Root) – und llama.cpp
  durch Neubau der neuesten Fassung. AppImages mit `.zsync` werden per
  Delta-Aktualisierung mitgezogen.
- Jetzt für mehrere Distributionen: System-Update-Prüfung und -Installation
  laufen auch auf Debian/Ubuntu (apt), Arch Linux (pacman/checkupdates)
  und openSUSE (zypper) – über neue, streng geprüfte Helfer-Schritte.
  Fedora bleibt das Haupt-Testsystem.
- Alle Update-Quellen laufen jetzt parallel im Hintergrund (Systempakete,
  Flatpak-Apps und -Laufzeiten, Firmware, Werkzeuge, eigenständige Apps);
  Fortschritt wird als „x/y Quellen“ angezeigt. Firmware-Metadaten werden
  nur bei erzwungener Neusuche erneut geladen.
- Neuer Hintergründog-Check (systemd-User-Timer) prüft eigenständige Apps
  mit und meldet verfügbare automatische Updates.
- Tests für Erkennung, sicheres Entpacken und Austauschen, Installationsplan
  und parallele Prüfung.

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
