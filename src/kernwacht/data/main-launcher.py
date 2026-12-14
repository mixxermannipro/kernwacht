#!/usr/bin/env python3
"""Starterskript für Kernwacht (Desktop-Integration).

Setzt PYTHONPATH auf den installierten Pfad und startet die App.
"""
import sys
from pathlib import Path

INSTALL = Path.home() / ".local" / "share" / "kernwacht"
sys.path.insert(0, str(INSTALL))

from kernwacht.main import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())