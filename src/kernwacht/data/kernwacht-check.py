"""Ultra-leichter Oneshot-Check für den systemd --user Timer.

Liest nur: dnf5 check-upgrade, flatpak remote-ls --updates (Apps + Laufzeiten)
sowie die günstigen Benutzerwerkzeuge npm, Cargo und rustup.
Beendet sich sofort danach. Benachrichtigt bei Bedarf per notify-send
(ausschaltbar in den Einstellungen unter „Benachrichtigungen“).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

_here = Path(__file__).resolve().parent
for _cand in (_here, _here.parent.parent):
    if (_cand / "kernwacht").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from kernwacht.backend.updater import UpdaterService  # noqa: E402
from kernwacht.backend.util import CONFIG_FILE, LAST_CHECK_FILE, load_json, save_json  # noqa: E402


def main() -> int:
    svc = UpdaterService()
    # Nur die günstigen Quellen prüfen (kein Firmware-Check im Hintergrund)
    dnf_items, _ = svc._check_dnf(refresh=False)
    fp_items, _ = svc._check_flatpak()
    runtime_items, _ = svc._check_flatpak_runtimes()
    tool_items, _skipped, _errors = svc._check_tools()
    total = len(dnf_items) + len(fp_items) + len(runtime_items) + len(tool_items)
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
