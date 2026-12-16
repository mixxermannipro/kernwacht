"""Eigenständige Apps: erkennen, aktualisieren und sicher entpacken.

Deckt Programme ab, die weder über DNF5 noch über Flatpak verwaltet werden:
  - Google Antigravity unter /opt/antigravity (offizielle Downloadseite)
  - Electron-Apps mit resources/app-update.yml (GitHub oder generischer Feed)
  - llama.cpp-Werkzeuge unter ~/.local/bin (GitHub-Commit)
Außerdem enthält dieses Modul den sicheren Installationsweg für Antigravity
(Download, geprüftes Entpacken, Austausch mit Rückroll-Option).
"""
from __future__ import annotations

import argparse
import configparser
import gzip
import json
import os
import platform
import re
import shlex
import shutil
import struct
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

ANTIGRAVITY_PAGE_URL = "https://antigravity.google/download"
ANTIGRAVITY_DIR = "/opt/antigravity"
ANTIGRAVITY_URL_PREFIX = "https://storage.googleapis.com/antigravity-public/antigravity-hub/"
ANTIGRAVITY_ARCHIVE_RE = re.compile(
    r"^https://storage\.googleapis\.com/antigravity-public/antigravity-hub/"
    r"([0-9][0-9A-Za-z._-]{0,63})/linux-(x64|arm)/Antigravity\.tar\.gz$"
)
_ANTIGRAVITY_BUILD_RE = re.compile(r"^[0-9][0-9A-Za-z._-]{0,63}$")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_USER_AGENT = "Kernwacht/2.2 (update check)"


def valid_antigravity_build(build: str) -> bool:
    return isinstance(build, str) and bool(_ANTIGRAVITY_BUILD_RE.fullmatch(build))


def valid_antigravity_url(url: str) -> bool:
    return isinstance(url, str) and bool(ANTIGRAVITY_ARCHIVE_RE.fullmatch(url))


def valid_antigravity_target(path: str) -> bool:
    """Nur der bekannte Antigravity-Installationsordner ist erlaubt."""
    return isinstance(path, str) and os.path.normpath(path) == ANTIGRAVITY_DIR


def detect_arch() -> str:
    machine = platform.machine().lower()
    if machine in ("aarch64", "arm64"):
        return "arm"
    return "x64"


def version_key(version: str) -> tuple[int, ...]:
    """Vergleichbare Zahlenfolge aus einer Versionsangabe (z. B. v1.12.7)."""
    nums = [int(x) for x in re.findall(r"\d+", str(version or "").lstrip("vV"))][:8]
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums)


def is_newer_version(latest: str, current: str) -> bool:
    if not re.search(r"\d", str(latest or "")) or not re.search(r"\d", str(current or "")):
        return False
    return version_key(latest) > version_key(current)


def parse_antigravity_download_page(html: str, arch: str = "x64") -> dict | None:
    """Liest die offizielle Linux-Archiv-URL und den Build aus der Downloadseite."""
    if arch not in ("x64", "arm"):
        arch = "x64"
    pattern = re.compile(
        r"https://storage\.googleapis\.com/antigravity-public/antigravity-hub/"
        r"([0-9][0-9A-Za-z._-]{0,63})/linux-" + arch + r"/Antigravity\.tar\.gz"
    )
    m = pattern.search(html or "")
    if not m:
        return None
    url = m.group(0)
    build = m.group(1)
    if not valid_antigravity_build(build) or not valid_antigravity_url(url):
        return None
    return {"url": url, "build": build, "version": build.split("-", 1)[0]}


def parse_app_update_yml(text: str) -> dict:
    """Parst die einfache Schlüssel:Wert-Form von electron-builder app-update.yml."""
    data: dict[str, str] = {}
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s.startswith(("#", "-")) or ":" not in s:
            continue
        key, value = s.split(":", 1)
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", key):
            continue
        data[key] = value.strip().strip("\"'")
    return data


def read_asar_package_json(path: Path | str) -> dict:
    """Liest package.json aus einem Electron-ASAR-Archiv (nur Kopfdaten)."""
    p = Path(path)
    try:
        with p.open("rb") as f:
            head = f.read(16)
            if len(head) < 16:
                return {}
            _a, pickle_size, _c, json_size = struct.unpack("<IIII", head)
            if json_size <= 0 or json_size > 32 * 1024 * 1024:
                return {}
            raw_header = f.read(json_size)
            if len(raw_header) != json_size:
                return {}
            tree = json.loads(raw_header.decode("utf-8", "replace"))
            if not isinstance(tree, dict):
                return {}
            node = (tree.get("files") or {}).get("package.json")
            if not isinstance(node, dict):
                return {}
            try:
                offset = int(node.get("offset"))
                size = int(node.get("size"))
            except (TypeError, ValueError):
                return {}
            if offset < 0 or size <= 0 or size > 4 * 1024 * 1024:
                return {}
            data_start = 8 + pickle_size
            if data_start < 16 or data_start > 64 * 1024 * 1024:
                return {}
            f.seek(data_start + offset)
            raw_pkg = f.read(size)
            if len(raw_pkg) != size:
                return {}
            pkg = json.loads(raw_pkg.decode("utf-8", "replace"))
            return pkg if isinstance(pkg, dict) else {}
    except (OSError, ValueError, struct.error, json.JSONDecodeError):
        return {}


def desktop_info_for_dir(app_dir: Path | str, dirs: list[Path] | None = None) -> dict:
    """Findet Name, Icon und Desktop-Datei, deren Exec auf app_dir zeigt."""
    app_norm = os.path.normpath(str(app_dir))
    folders = dirs if dirs is not None else [
        Path.home() / ".local/share/applications",
        Path("/usr/share/applications"),
    ]
    for folder in folders:
        if not Path(folder).is_dir():
            continue
        for dp in sorted(Path(folder).glob("*.desktop")):
            try:
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                cp.optionxform = str
                with open(dp, encoding="utf-8", errors="replace") as f:
                    cp.read_string("[Desktop Entry]\n" + f.read())
                entry = cp["Desktop Entry"]
                if entry.getboolean("NoDisplay", fallback=False):
                    continue
                try:
                    tokens = shlex.split(entry.get("Exec", ""))
                except ValueError:
                    continue
                if not tokens:
                    continue
                program = os.path.normpath(os.path.expanduser(tokens[0]))
                if program == app_norm or program.startswith(app_norm + os.sep):
                    return {
                        "name": entry.get("Name", "").strip(),
                        "icon": entry.get("Icon", "").strip(),
                        "desktop": str(dp),
                    }
            except (configparser.Error, OSError, KeyError, ValueError):
                continue
    return {}


def find_antigravity_install() -> Path | None:
    home = Path.home()
    for candidate in (
        Path(ANTIGRAVITY_DIR),
        home / ".local/share/antigravity",
        home / "Applications/Antigravity",
    ):
        if candidate.is_dir():
            return candidate
    return None


def read_antigravity_installed(app_dir: Path | str) -> tuple[str, str]:
    """Gibt (Anzeige-Version, Build) der installierten Antigravity-Fassung zurück."""
    root = Path(app_dir)
    build = ""
    try:
        build = (root / ".installed_build").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    pkg = read_asar_package_json(root / "resources" / "app.asar")
    pkg_version = str(pkg.get("version") or "").strip()
    if build:
        return build.split("-", 1)[0], build
    return pkg_version, ""


def discover_app_update_configs(roots: list[Path] | None = None) -> list[dict]:
    """Sucht Electron-Apps mit eigener Update-Konfiguration in üblichen Ordnern."""
    home = Path.home()
    search_roots = roots if roots is not None else [
        Path("/opt"),
        home / ".local/share",
        home / ".local/opt",
        home / "Applications",
    ]
    seen: set[str] = set()
    apps: list[dict] = []
    for root in search_roots:
        root = Path(root)
        if not root.is_dir():
            continue
        try:
            children = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in children:
            if not child.is_dir():
                continue
            config_path = child / "resources" / "app-update.yml"
            if not config_path.is_file():
                continue
            try:
                with open(config_path, encoding="utf-8", errors="replace") as f:
                    config = parse_app_update_yml(f.read(65536))
            except OSError:
                continue
            provider = str(config.get("provider") or "").strip().lower()
            if not provider:
                continue
            key = os.path.realpath(str(child))
            if key in seen:
                continue
            seen.add(key)
            pkg = read_asar_package_json(child / "resources" / "app.asar")
            version = str(pkg.get("version") or "").strip()
            desktop = desktop_info_for_dir(child)
            name = (desktop.get("name") or str(pkg.get("name") or child.name)).strip()
            apps.append({
                "app_dir": str(child),
                "name": name,
                "package_name": str(pkg.get("name") or "").strip(),
                "version": version,
                "provider": provider,
                "owner": str(config.get("owner") or "").strip(),
                "repo": str(config.get("repo") or "").strip(),
                "url": str(config.get("url") or "").strip(),
                "updater_cache": str(config.get("updaterCacheDirName") or "").strip(),
                "desktop": desktop.get("desktop", ""),
                "desktop_icon": desktop.get("icon", ""),
                "config_path": str(config_path),
            })
    return apps


def http_get(url: str, timeout: int = 15, headers: dict | None = None) -> bytes:
    """Kleiner HTTPS-Abruf mit gzip-Unterstützung und kurzer Zeitgrenze."""
    from urllib.parse import urlparse

    if urlparse(url).scheme != "https":
        raise ValueError("Nur HTTPS-Adressen sind erlaubt.")
    request_headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "*/*",
        "Accept-Encoding": "gzip",
    }
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
        if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
            data = gzip.decompress(data)
        return data


def fetch_antigravity_release(arch: str | None = None) -> dict:
    html = http_get(ANTIGRAVITY_PAGE_URL, timeout=15).decode("utf-8", "replace")
    release = parse_antigravity_download_page(html, arch or detect_arch())
    if not release:
        raise LookupError("Die offizielle Antigravity-Seite enthielt keine Linux-Fassung.")
    return release


def valid_github_slug(value: str) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", value))


def fetch_github_latest(owner: str, repo: str) -> dict:
    if not valid_github_slug(owner) or not valid_github_slug(repo):
        raise ValueError("Ungültiger GitHub-Name.")
    url = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    raw = http_get(url, timeout=15, headers={"Accept": "application/vnd.github+json"})
    data = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(data, dict):
        raise ValueError("Unerwartete GitHub-Antwort.")
    tag = str(data.get("tag_name") or data.get("name") or "").strip()
    version = tag.lstrip("vV")
    return {
        "version": version,
        "tag": tag,
        "url": str(data.get("html_url") or f"https://github.com/{owner}/{repo}/releases"),
        "assets": [str(a.get("name") or "") for a in (data.get("assets") or []) if isinstance(a, dict)],
    }


def fetch_generic_latest(url: str) -> dict:
    base = (url or "").strip()
    if not base.startswith("https://"):
        raise ValueError("Ungültige generische Update-Adresse.")
    meta_url = base.rstrip("/") + "/latest-linux.yml"
    text = http_get(meta_url, timeout=15).decode("utf-8", "replace")
    version = ""
    for line in text.splitlines():
        m = re.match(r"^\s*version:\s*['\"]?([^'\"\s]+)", line)
        if m:
            version = m.group(1)
            break
    if not version:
        raise LookupError("Die Update-Datei enthielt keine Version.")
    return {"version": version, "url": base, "meta_url": meta_url}


# --------------------------------------------------------------- Installer --

def _safe_archive_member(dest: Path, member: tarfile.TarInfo) -> bool:
    name = member.name
    if not name or name.startswith("/") or "\x00" in name:
        return False
    normalized = os.path.normpath(name)
    if normalized == ".." or normalized.startswith("../"):
        return False
    if member.isdev() or member.isfifo():
        return False
    dest_str = str(dest.resolve())
    if member.issym() or member.islnk():
        link = member.linkname
        if not link or link.startswith("/") or "\x00" in link:
            return False
        if member.issym():
            base = os.path.dirname(os.path.join(dest_str, normalized))
            target = os.path.normpath(os.path.join(base, link))
        else:
            target = os.path.normpath(os.path.join(dest_str, link))
        if target != dest_str and not target.startswith(dest_str + os.sep):
            return False
    return True


def safe_extract_tar(archive: Path | str, dest: Path | str) -> Path:
    """Entpackt ein Antigravity-Archiv geschützt und liefert den App-Innenordner."""
    dest_path = Path(dest)
    dest_path.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive, "r:gz") as tf:
            members = tf.getmembers()
            if not members or len(members) > 50000:
                raise ValueError("Das Archiv enthält keine oder zu viele Dateien.")
            total = 0
            for member in members:
                if not _safe_archive_member(dest_path, member):
                    raise ValueError("Das Archiv enthält einen unsicheren Pfad.")
                total += max(0, int(member.size))
                if total > 6 * 1024 ** 3:
                    raise ValueError("Das Archiv ist unerwartet groß.")
            try:
                tf.extractall(dest_path, filter="data")
            except TypeError:  # Python < 3.12 ohne Filter
                tf.extractall(dest_path)
    except (tarfile.TarError, OSError) as exc:
        raise ValueError(f"Das Archiv konnte nicht entpackt werden: {exc}") from exc

    candidates: list[Path] = []
    if (dest_path / "antigravity").is_file():
        candidates.append(dest_path)
    for entry in dest_path.iterdir():
        if entry.is_dir() and (entry / "antigravity").is_file():
            candidates.append(entry)
    if len(candidates) != 1:
        raise ValueError("Das Antigravity-Programm wurde im Archiv nicht gefunden.")
    app_root = candidates[0]
    if not (app_root / "resources" / "app.asar").is_file():
        raise ValueError("Das Archiv wirkt unvollständig (resources/app.asar fehlt).")
    return app_root


def download_file(url: str, dest: Path | str, timeout: int = 120,
                  progress=None) -> Path:
    """Lädt das offizielle Antigravity-Archiv; nur bekannte URLs sind erlaubt."""
    if not valid_antigravity_url(url):
        raise ValueError("Ungültige Antigravity-Downloadadresse.")
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={
        "User-Agent": "Kernwacht/2.2 (Antigravity update)",
        "Accept-Encoding": "identity",
    })
    last_reported = -1
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest_path, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            got += len(chunk)
            if progress and total:
                pct = int(got * 100 / total)
                if pct >= last_reported + 10:
                    last_reported = pct
                    progress(got, total)
    if got <= 0:
        raise IOError("Die heruntergeladene Datei ist leer.")
    if total and got != total:
        raise IOError("Der Download war unvollständig.")
    if progress:
        progress(got, total or got)
    return dest_path


def install_antigravity_archive(archive: Path | str, build: str,
                                target_dir: Path | str) -> None:
    """Tauscht die Antigravity-Dateien sicher aus; bei Fehler wird zurückgerollt."""
    if not valid_antigravity_build(build):
        raise ValueError("Ungültiger Build-Name.")
    target = Path(target_dir)
    if not target.is_dir():
        raise FileNotFoundError(f"Installationsordner fehlt: {target}")
    if not os.access(target, os.W_OK):
        raise PermissionError(f"Keine Schreibrechte für {target}.")

    stage = Path(tempfile.mkdtemp(prefix=".kernwacht-new-", dir=str(target)))
    old = Path(tempfile.mkdtemp(prefix=".kernwacht-old-", dir=str(target)))
    moved_new: list[Path] = []
    backup_moved = False
    try:
        extract_dir = stage / "extract"
        extract_dir.mkdir()
        app_root = safe_extract_tar(archive, extract_dir)
        if not (app_root / "antigravity").is_file():
            raise ValueError("Das Antigravity-Programm fehlt im Archiv.")

        backup_moved = True
        for entry in list(target.iterdir()):
            if entry.name in (stage.name, old.name):
                continue
            os.replace(entry, old / entry.name)
        for entry in list(app_root.iterdir()):
            dest = target / entry.name
            os.replace(entry, dest)
            moved_new.append(dest)
        (target / ".installed_build").write_text(build + "\n", encoding="utf-8")
        if not (target / "antigravity").is_file():
            raise RuntimeError("Die neue Antigravity-Datei fehlt nach dem Austausch.")
        try:
            os.chmod(target / "antigravity", 0o755)
        except OSError:
            pass
    except Exception:
        for path in moved_new:
            try:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            except OSError:
                pass
        if backup_moved:
            try:
                build_file = target / ".installed_build"
                if build_file.exists():
                    build_file.unlink()
            except OSError:
                pass
            for entry in list(old.iterdir()):
                try:
                    os.replace(entry, target / entry.name)
                except OSError:
                    pass
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    shutil.rmtree(old, ignore_errors=True)
    _sync_antigravity_bin_link(target)


def _sync_antigravity_bin_link(target: Path) -> None:
    """Hält ~/.local/bin/antigravity auf die offizielle Installation zeigen."""
    if os.path.normpath(str(target)) != ANTIGRAVITY_DIR:
        return
    try:
        bin_link = Path.home() / ".local" / "bin" / "antigravity"
        if not bin_link.parent.is_dir():
            return
        wanted = (target / "antigravity").resolve()
        if bin_link.is_symlink():
            if bin_link.resolve() == wanted:
                return
            bin_link.unlink()
            bin_link.symlink_to(target / "antigravity")
        elif not bin_link.exists():
            bin_link.symlink_to(target / "antigravity")
    except OSError:
        pass


def install_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Aktualisiert eigenständige Apps für Kernwacht.",
    )
    parser.add_argument("--app", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--build", required=True)
    parser.add_argument("--dir", required=True)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 2)

    if args.app != "antigravity":
        print("Unbekannte App.", file=sys.stderr, flush=True)
        return 2
    if not valid_antigravity_url(args.url):
        print("Ungültige Downloadadresse.", file=sys.stderr, flush=True)
        return 2
    if not valid_antigravity_build(args.build):
        print("Ungültiger Build-Name.", file=sys.stderr, flush=True)
        return 2
    if not valid_antigravity_target(args.dir):
        print("Ungültiger Installationsordner.", file=sys.stderr, flush=True)
        return 2
    target = Path(args.dir)
    if not target.is_dir():
        print(f"Installationsordner fehlt: {target}", file=sys.stderr, flush=True)
        return 1
    if not os.access(target, os.W_OK):
        print(f"Keine Schreibrechte für {target}. Bitte die App manuell aktualisieren.",
              file=sys.stderr, flush=True)
        return 1

    cache_base = Path(os.environ.get(
        "XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "kernwacht"
    try:
        cache_base.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="antigravity-", dir=str(cache_base)))
    except OSError as exc:
        print(f"Arbeitsordner konnte nicht angelegt werden: {exc}", file=sys.stderr, flush=True)
        return 1

    archive = work / "Antigravity.tar.gz"
    label = args.build.split("-", 1)[0]
    try:
        print(f"Lade Google Antigravity {label} herunter …", flush=True)

        def report(got: int, total: int) -> None:
            if total:
                print(f"  {int(got * 100 / total)} % geladen", flush=True)

        download_file(args.url, archive, progress=report)
        print("Installiere Aktualisierung …", flush=True)
        install_antigravity_archive(archive, args.build, target)
        print(f"Google Antigravity wurde auf {label} aktualisiert.", flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001 – CLI meldet verständlich statt Traceback
        print(f"Update fehlgeschlagen: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
