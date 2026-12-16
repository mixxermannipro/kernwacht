"""Leichter Oneshot-Check für den systemd --user Timer.

Prüft nur die günstigen Quellen parallel: dnf5 check-upgrade, Flatpak-Apps
und -Laufzeiten, die Benutzerwerkzeuge npm/Cargo/rustup sowie eigenständige
Apps (Google Antigravity und weitere Electron-Apps mit eigenem Update-Kanal).
Beendet sich sofort danach. Benachrichtigt bei Bedarf per notify-send
(ausschaltbar in den Einstellungen unter „Benachrichtigungen“).
"""
from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_here = Path(__file__).resolve().parent
for _cand in (_here, _here.parent.parent):
    if (_cand / "kernwacht").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from kernwacht.backend.updater import UpdaterService  # noqa: E402
from kernwacht.backend.util import CONFIG_FILE, LAST_CHECK_FILE, load_json, save_json  # noqa: E402


def main() -> int:
    svc = UpdaterService()

    def _dnf():
        try:
            items, _ = svc._check_dnf(refresh=False)
            return len(items)
        except Exception:  # noqa: BLE001
            return 0

    def _flatpak():
        try:
            items, _ = svc._check_flatpak()
            return len(items)
        except Exception:  # noqa: BLE001
            return 0

    def _runtimes():
        try:
            items, _ = svc._check_flatpak_runtimes()
            return len(items)
        except Exception:  # noqa: BLE001
            return 0

    def _tools():
        try:
            items, _skipped, _errors = svc._check_tools()
            return len(items)
        except Exception:  # noqa: BLE001
            return 0

    def _standalone():
        try:
            items, _errors = svc._check_standalone()
            # Nur automatisch installierbare Updates zählen für die Meldung
            return len([it for it in items if not it.get("manual")])
        except Exception:  # noqa: BLE001
            return 0

    with ThreadPoolExecutor(max_workers=5) as pool:
        counts = list(pool.map(
            lambda fn: fn(), (_dnf, _flatpak, _runtimes, _tools, _standalone)))
    total = sum(counts)
    save_json(LAST_CHECK_FILE, {"ts": int(time.time()), "total": total})
    cfg = load_json(CONFIG_FILE, {})
    if total > 0 and cfg.get("notifications", True) is not False:
        try:
            from kernwacht.backend.util import run
            run(["notify-send", "--app-name=Kernwacht",
                 f"{total} Updates verfügbar",
                 "Kernwacht öffnen, um zu installieren."], timeout=10)
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
