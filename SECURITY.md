# Sicherheitsrichtlinie

## Unterstützte Versionen

Sicherheitsupdates erscheinen für die jeweils aktuelle Hauptversion (2.x).

## Sicherheitslücke melden

Bitte Sicherheitslücken **nicht** als öffentliches Issue melden. Nutze
stattdessen die privaten GitHub Security Advisories:

1. Repository auf GitHub öffnen.
2. Den Reiter **Security** wählen.
3. **Report a vulnerability** anklicken.

Dort kannst du die Lücke vertraulich beschreiben. Hilfreich sind:

- betroffene Version und Fedora-/KDE-Version,
- eine kurze Beschreibung der Auswirkung,
- Schritte zum Nachstellen,
- ein Vorschlag für die Behebung, falls vorhanden.

Bitte keine echten Passwörter, Tokens oder personenbezogenen Daten mitschicken.

## Sicherheitsmodell

Kernwacht trennt lesende und schreibende Systemvorgänge:

- Lesende Vorgänge laufen ohne Root-Rechte.
- Schreibende Vorgänge laufen ausschließlich über feste Subkommandos des
  Helpers `kernwacht-helper` per `pkexec`.
- Jede Argumentliste wird vor der Ausführung validiert. Das gilt auch für
  `openwhispr-install` (nur Versionsnummer `X.Y.Z`, festes Ziel
  `/opt/OpenWhispr`, feste Bereitstellung unter dem Benutzer-Cache;
  der Helfer entpackt nichts, sondern tauscht nur den geprüften Baum aus
  und rollt bei Fehlern zurück).
- Drei getrennte Polkit-Aktionen begrenzen Update-, Verwaltungs- und
  Konfigurationsrechte.
- Die Passwortfrei-Regel gilt nur für Updates, nur für den eingerichteten
  Benutzer und nur innerhalb der Gruppe `wheel`.
- Es werden keine Passwörter gespeichert und keine Telemetriedaten gesendet.

## Prüfung vor Veröffentlichung

- `PYTHONPATH=src python -m pytest tests/ -v`
- Headless-Start der QML-Oberfläche
- Test der Helper-Validierung (`tests/test_helper_security.py`)
- Suche nach versehentlich eingecheckten Geheimnissen und lokalen Pfaden
