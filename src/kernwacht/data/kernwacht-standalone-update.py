#!/usr/bin/env python3
"""Startet ein Updateskript für eigenständige Apps (ohne Root, ohne Shell)."""
from __future__ import annotations

import sys
from pathlib import Path

_here = Path(__file__).resolve()
for _candidate in (_here.parents[2], _here.parents[1]):
    if (_candidate / "kernwacht").is_dir():
        if str(_candidate) not in sys.path:
            sys.path.insert(0, str(_candidate))
        break

from kernwacht.backend.standalone import install_main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(install_main(sys.argv[1:]))
