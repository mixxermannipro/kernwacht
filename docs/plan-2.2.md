# Plan 2.2 – Eigenständige Apps und parallele Update-Prüfung

## Ziel

Kernwacht soll auch eigenständig installierte Apps wie Google Antigravity
erkennen und aktualisieren können. Alle Update-Quellen werden deutlich
schneller geprüft, indem sie parallel im Hintergrund laufen.

## Schritte

1. **Eigenständige Apps erkennen**
   - Google Antigravity unter `/opt/antigravity`: installierten Build aus
     `.installed_build` und aktuelle Linux-Fassung von der offiziellen
     Downloadseite auslesen.
   - Weitere Electron-Apps mit `resources/app-update.yml` finden
     (GitHub-Provider und generische Provider).
   - llama.cpp-Installation unter `~/.local/bin` mit dem neuesten
     GitHub-Commit abgleichen.
   - Manuelle Einträge klar von automatisch installierbaren Updates trennen.

2. **Sichere Antigravity-Aktualisierung**
   - Nur die offizielle URL-Präfix und gültige Build-Namen zulassen.
   - Download und Entpacken mit Schutz gegen Pfad-Ausbrüche.
   - Vorhandene Installation sichern, neue Dateien einsetzen, bei Fehler
     zurückrollen; keine Benutzerdaten anfassen.
   - Ablauf im Benutzerordner über `UserRunner`; kein Root nötig, weil
     `/opt/antigravity` dem Benutzer gehört.

3. **Parallel und schneller prüfen**
   - Alle Update-Quellen gleichzeitig starten (DNF5, Flatpak-Apps,
     Flatpak-Laufzeiten, Firmware, Werkzeuge, AppImages, eigenständige Apps).
   - Innerhalb der Quellen Benutzer/System, npm/Cargo/rustup, Cargo-Abfragen
     und DNF-Zusatzabfragen parallelisieren.
   - Firmware-Metadaten nur bei erzwungener Suche neu laden.
   - Fortschritt „x/y Quellen“ im Hintergrund melden.

4. **Oberfläche, Tests, Doku**
   - Neue Gruppe „Eigenständige Apps“ mit Auswahl, automatischen Updates
     und manuellen Hinweisen.
   - Tests für Parser, Erkennung, Parallelität, Installationsschritt und
     sicheres Entpacken.
   - Version 2.2.0, README und CHANGELOG aktualisieren; Branch pushen und
     Pull Request öffnen (nicht mergen).
