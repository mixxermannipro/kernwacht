"""Icon-Zuordnung: löst Icon-Namen/IDs gegen das System-Icon-Theme auf.

QML nutzt IconImage mit Namen (läuft über das plattformnative Theme,
unter KDE also Breeze/XDG). Dieser Provider liefert Fallback-Pfade und
prüft, ob ein Icon überhaupt existiert.
"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtGui import QIcon

_ICON_EXTS = (".svg", ".png", ".xpm")
_SEARCH_DIRS = (
    Path.home() / ".local/share/icons",
    Path.home() / ".local/share/flatpak/exports/share/icons",
    Path("/var/lib/flatpak/exports/share/icons"),
    Path("/usr/share/icons"),
    Path("/usr/share/pixmaps"),
)

_PREFERRED_THEMES = ("hicolor", "breeze", "Adwaita", "AdwaitaLegacy")
_PREFERRED_SIZES = ("scalable", "64x64", "64", "48x48", "48", "128x128", "128", "32x32", "32", "256x256", "256", "24", "22", "16x16", "16", "apps")
_SIZE_RANK = {sz: idx for idx, sz in enumerate(_PREFERRED_SIZES)}

_INDEX: dict[str, str] | None = None
_INDEX_DARK: dict[str, str] | None = None


def _score_parts(dir_parts: tuple[str, ...], ext: str) -> tuple[int, int, int]:
    """Niedrigerer Score = besseres Icon (apps/SVG/48-64px bevorzugt)."""
    ext_score = 0 if ext == ".svg" else (1 if ext == ".png" else 2)
    cat_score = 0 if "apps" in dir_parts else 1
    size_score = len(_PREFERRED_SIZES)
    for part in dir_parts:
        r = _SIZE_RANK.get(part)
        if r is not None and r < size_score:
            size_score = r
    return (cat_score, ext_score, size_score)


def _scan_files(folder: str, theme_bias: int, dir_parts: tuple[str, ...],
                index: dict[str, tuple[tuple[int, int, int, int], str]]) -> None:
    try:
        with os.scandir(folder) as it:
            for entry in it:
                name = entry.name
                dot = name.rfind(".")
                if dot <= 0:
                    continue
                ext = name[dot:]
                if ext not in _ICON_EXTS:
                    continue
                if not entry.is_file():
                    continue
                stem = name[:dot]
                sc = (theme_bias, *_score_parts(dir_parts, ext))
                prev = index.get(stem)
                if prev is None or sc < prev[0]:
                    index[stem] = (sc, entry.path)
    except OSError:
        pass


def _build_index(prefer_dark: bool = False) -> dict[str, str]:
    index: dict[str, tuple[tuple[int, int, int, int], str]] = {}
    for base in _SEARCH_DIRS:
        if not base.is_dir():
            continue
        if base.name == "pixmaps":
            _scan_files(str(base), 1, ("pixmaps",), index)
            continue
        try:
            with os.scandir(base) as it:
                themes = [e for e in it if e.is_dir()]
        except OSError:
            continue
        themes.sort(key=lambda e: (
            _PREFERRED_THEMES.index(e.name) if e.name in _PREFERRED_THEMES else 99,
            (0 if "dark" in e.name.lower() else 1) if prefer_dark else (1 if "dark" in e.name.lower() else 0),
            e.name,
        ))
        for theme_entry in themes:
            tname = theme_entry.name
            if "cursors" in tname:
                continue
            is_dark_theme = "dark" in tname.lower()
            if prefer_dark:
                theme_bias = 0 if (tname in ("hicolor", "breeze-dark") or is_dark_theme) else (
                    1 if tname == "breeze" else 2
                )
            else:
                theme_bias = 0 if tname in ("hicolor", "breeze") else (
                    2 if is_dark_theme else 1
                )
            try:
                with os.scandir(theme_entry.path) as r_it:
                    for root_entry in r_it:
                        if not root_entry.is_dir():
                            continue
                        rname = root_entry.name
                        if rname in ("cursors", "animations", "emotes"):
                            continue
                        _scan_files(root_entry.path, theme_bias, (rname,), index)
                        try:
                            with os.scandir(root_entry.path) as s_it:
                                for sub in s_it:
                                    if sub.is_dir():
                                        _scan_files(sub.path, theme_bias, (rname, sub.name), index)
                        except OSError:
                            pass
            except OSError:
                pass
    return {k: v[1] for k, v in index.items()}


def preload() -> None:
    """Baut beide Icon-Indizes einmalig auf (für den Hintergrund-Thread gedacht).

    Der erste resolve_icon-Aufruf durchsucht sonst alle Icon-Ordner – das
    darf niemals im UI-Thread passieren und würde das Fenster einfrieren.
    """
    global _INDEX, _INDEX_DARK
    if _INDEX is None:
        _INDEX = _build_index(prefer_dark=False)
    if _INDEX_DARK is None:
        _INDEX_DARK = _build_index(prefer_dark=True)


def icons_ready() -> bool:
    return _INDEX is not None


def resolve_icon(name: str, dark: bool = False) -> str | None:
    """Gibt den besten Dateipfad für einen Icon-Namen zurück (oder None)."""
    global _INDEX, _INDEX_DARK
    if not name:
        return None
    p = Path(name)
    if p.is_absolute() and p.exists():
        return str(p)
    stem = p.stem if p.suffix in _ICON_EXTS else name
    if dark:
        if _INDEX_DARK is None:
            _INDEX_DARK = _build_index(prefer_dark=True)
        return _INDEX_DARK.get(stem) or _INDEX_DARK.get(name)
    if _INDEX is None:
        _INDEX = _build_index(prefer_dark=False)
    return _INDEX.get(stem) or _INDEX.get(name)


def qicon_for(name: str) -> QIcon:
    """QIcon aus Theme oder Fallback 'application-x-executable'."""
    path = resolve_icon(name)
    if path:
        ic = QIcon.fromTheme(name)
        if not ic.isNull():
            return ic
        return QIcon(path)
    return QIcon.fromTheme("application-x-executable")