# Beitragen zu Kernwacht

Danke für dein Interesse. Kernwacht ist eine native Fedora-KDE-App und
folgt bewusst einem kleinen, klar abgegrenzten Funktionsumfang.

## Bevor du beginnst

- Bei größeren Änderungen zuerst ein Issue öffnen und den Ansatz abstimmen.
- Sicherheitslücken nicht öffentlich melden – siehe [SECURITY.md](SECURITY.md).
- Keine personenbezogenen Daten, Zugangsdaten oder lokalen Pfade committen.

## Entwicklung

```bash
python3 -m venv .venv
.venv/bin/pip install PySide6-Essentials pytest
PYTHONPATH=src .venv/bin/python -m pytest tests/ -v
```

Bitte alle Tests vor einem Pull Request ausführen. Für Oberflächenänderungen
zusätzlich einen Headless-Start durchführen:

```bash
QT_QPA_PLATFORM=offscreen QQC2_STYLE=Basic PYTHONPATH=src \
  .venv/bin/python -m kernwacht
```

## Pull Requests

- Ein Ziel pro Pull Request, kleine und nachvollziehbare Änderungen.
- Neue Logik mit einem Test absichern.
- Bestehende Muster, Namen und die deutsche Oberflächensprache beibehalten.
- Im PR-Text erklären: Was ändert sich, warum, wie wurde es geprüft und
  welches Risiko besteht.
- Keine generierten Dateien, Caches oder virtuellen Umgebungen einchecken.

## Sicherheitsrelevante Bereiche

Änderungen an folgenden Dateien brauchen besonders sorgfältige Prüfung:

- `src/kernwacht/data/kernwacht-helper*`
- `src/kernwacht/data/org.kernwacht.policy`
- `src/kernwacht/backend/privileged_helper.py`
- `src/kernwacht/backend/install_flow.py`

Argumente für Root-Aktionen müssen weiterhin streng validiert und über feste
Subkommandos ausgeführt werden. Niemals eine Shell mit freien Argumenten
starten.

## Lizenz

Mit dem Einreichen eines Beitrags erklärst du dich einverstanden, dass dein
Beitrag unter der MIT-Lizenz dieses Projekts veröffentlicht wird.
