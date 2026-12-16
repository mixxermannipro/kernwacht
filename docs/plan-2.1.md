# Plan 2.1 – alle Update-Quellen, zuverlässige Icons, einfache Bedienung

## Ziel
Kernwacht soll im Alltag alle auf dem System üblichen Update-Wege erfassen und
auch für Einsteiger verständlich erklären. Logos und App-Icons sollen überall
zuverlässig erscheinen.

## Schritte
1. **Update-Prüfung erweitern** (`backend/updater.py`)
   - Flatpak-Apps und Flatpak-Laufzeiten getrennt je Benutzer/System prüfen.
   - Global installierte npm-Pakete (`npm outdated -g --json`) prüfen.
   - Mit Cargo installierte Werkzeuge (`cargo install --list`) gegen crates.io prüfen.
   - Rust-Toolchains und rustup (`rustup check`) prüfen.
   - AppImages in üblichen Ordnern und Desktop-Startern finden und als
     manuell zu prüfende Programme ausweisen (keine erfundenen Updates).
   - Fehlende Werkzeuge sauber als „übersprungen“ melden.
2. **Installation sicher anbinden** (`backend/install_flow.py`, `backend/util.py`)
   - Neue Quellen ohne Root im Benutzerordner aktualisieren; Argumente streng
     validieren (keine Shell, feste Argumentlisten).
   - Flatpak-Laufzeiten über die vorhandenen Flatpak-Schritte aktualisieren.
3. **Icons zuverlässig machen** (`backend/icon_provider.py`, `main.py`,
   `qml/components/AppIcon.qml`, `backend/process_groups.py`)
   - Flatpak-Refs/Runtime-IDs, Tool-Namen und Desktop-Verknüpfungen auflösen.
   - Passende generische Fallback-Icons statt leerer Flächen.
   - Icon-Cache bei Theme-/Index-Wechsel leeren und QML neu laden lassen.
4. **Oberfläche verständlicher machen** (`UpdatesView.qml`, `AppsView.qml`)
   - Klare Gruppen inklusive Laufzeiten, Werkzeugen und AppImage-Hinweisen.
   - Kurze Erklärungen, Passwort-Hinweis und Quellenstatus.
   - Hilfreiche Tipps für Auswahl und Mehrfach-Deinstallation.
5. **Doku, Version und Tests**
   - README, CHANGELOG und Version 2.1.0 aktualisieren.
   - Parser-, Sicherheits-, Installations-, Icon- und QML-Tests ergänzen.
6. **Abschluss**
   - Tests vollständig ausführen, Branch pushen, PR öffnen (nicht mergen).
   - Neue Version lokal installieren, alte ersetzen, Dock-Eintrag prüfen.

## Risiken und Rücknahme
- Netzwerkaufrufe für npm/Cargo/rustup können fehlschlagen: Sie werden als
  verständlicher Hinweis gemeldet und blockieren die übrigen Quellen nicht.
- AppImages liefern keine sichere automatische Update-Information: Sie werden
  nur angezeigt und erklären den manuellen Weg.
- Root-Rechte bleiben unverändert auf die vorhandene Whitelist beschränkt.
- Bei Problemen kann der Branch verworfen oder die Änderung per `git revert`
  zurückgenommen werden; Nutzerdaten werden vor der lokalen Installation
  nicht gelöscht (Einstellungen/Verlauf bleiben erhalten).
