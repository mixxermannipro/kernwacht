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
import subprocess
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


_VERSION_RE = re.compile(r"^\d+(\.\d+){1,3}(-[0-9A-Za-z][0-9A-Za-z.]*)?$")
_BINARY_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_LLAMA_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _cache_base() -> Path:
    return Path(os.environ.get(
        "XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "kernwacht"


def valid_version_string(version: str) -> bool:
    return isinstance(version, str) and len(version) <= 64 \
        and bool(_VERSION_RE.fullmatch(version))


def valid_electron_binary_name(name: str) -> bool:
    return isinstance(name, str) and ".." not in name \
        and bool(_BINARY_NAME_RE.fullmatch(name))


def valid_llama_sha(sha: str) -> bool:
    return isinstance(sha, str) and bool(_LLAMA_SHA_RE.fullmatch(sha))


def valid_github_release_url(url: str, owner: str, repo: str) -> bool:
    """Nur direkte GitHub-Release-Downloads dieses Repos (tar.gz) sind erlaubt."""
    if not valid_github_slug(owner or "") or not valid_github_slug(repo or ""):
        return False
    if not isinstance(url, str) or not url.endswith(".tar.gz"):
        return False
    pattern = re.compile(
        r"^https://github\.com/" + re.escape(owner) + "/" + re.escape(repo)
        + r"/releases/download/[^/\s]+/[A-Za-z0-9][A-Za-z0-9._-]*\.tar\.gz$")
    return bool(pattern.fullmatch(url))


def valid_generic_tar_url(url: str) -> bool:
    """Generischer HTTPS-Feed: nur tar.gz ohne Steuerzeichen oder Pfadtricks."""
    return (isinstance(url, str) and url.startswith("https://")
            and url.endswith(".tar.gz") and ".." not in url
            and not any(c in url for c in " \t\n;|&$`<>\'\""))


def valid_electron_target(path: str) -> bool:
    """Zielordner einer Electron-App: nur übliche Installationswurzeln."""
    if not isinstance(path, str) or not path:
        return False
    norm = os.path.normpath(path)
    if norm in ("/", "/opt") or os.path.basename(norm) in ("", ".", ".."):
        return False
    home = str(Path.home())
    roots = ("/opt/", home + "/.local/share/", home + "/.local/opt/",
             home + "/Applications/")
    return any(norm.startswith(root) for root in roots)


def valid_zsync_path(path: str) -> bool:
    if not isinstance(path, str) or not path.endswith(".zsync"):
        return False
    norm = os.path.normpath(os.path.expanduser(path))
    return norm.startswith(str(Path.home()) + os.sep) and Path(norm).is_file()


def select_electron_tar_asset(assets: list[dict]) -> dict | None:
    """Wählt das Linux-x64-tar.gz aus GitHub-Assets (ohne ARM/macOS/Windows)."""
    best = None
    best_score = 99
    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        url = str(asset.get("url") or "")
        low = name.lower()
        if not low.endswith(".tar.gz") or "arm" in low or "aarch" in low:
            continue
        if "mac" in low or "win" in low or "darwin" in low:
            continue
        if not (url.startswith("https://") and url.endswith(".tar.gz")):
            continue
        score = 0
        if "linux" in low:
            score -= 2
        if "x64" in low or "x86_64" in low or "amd64" in low:
            score -= 2
        if score < best_score:
            best = asset
            best_score = score
    return best


def electron_stage_dir(appkey: str, version: str) -> Path:
    """Bereitstellungsordner für den Root-Schritt (Helfer liest genau diesen Pfad)."""
    return _cache_base() / f"stage-{appkey}-{version}"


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
                        "program": os.path.basename(program),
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
                "exec_program": desktop.get("program", ""),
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
    assets: list[dict] = []
    for a in (data.get("assets") or []):
        if not isinstance(a, dict) or not a.get("name"):
            continue
        try:
            size = int(a.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        assets.append({
            "name": str(a.get("name") or ""),
            "url": str(a.get("browser_download_url") or ""),
            "size": size,
        })
    return {
        "version": version,
        "tag": tag,
        "url": str(data.get("html_url") or f"https://github.com/{owner}/{repo}/releases"),
        "assets": assets,
        "asset_names": [a["name"] for a in assets],
    }


def fetch_generic_latest(url: str) -> dict:
    base = (url or "").strip()
    if not base.startswith("https://"):
        raise ValueError("Ungültige generische Update-Adresse.")
    meta_url = base.rstrip("/") + "/latest-linux.yml"
    text = http_get(meta_url, timeout=15).decode("utf-8", "replace")
    version = ""
    file_path = ""
    for line in text.splitlines():
        m = re.match(r"^\s*version:\s*['\"]?([^'\"\s]+)", line)
        if m and not version:
            version = m.group(1)
            continue
        m2 = re.match(r"^\s*path:\s*['\"]?([^'\"\s]+)", line)
        if m2 and not file_path:
            file_path = m2.group(1)
    if not version:
        raise LookupError("Die Update-Datei enthielt keine Version.")
    return {"version": version, "url": base, "meta_url": meta_url, "path": file_path}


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


def safe_extract_tar(archive: Path | str, dest: Path | str,
                     binary: str = "antigravity",
                     marker: str = "resources/app.asar") -> Path:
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
    if (dest_path / binary).is_file():
        candidates.append(dest_path)
    for entry in dest_path.iterdir():
        if entry.is_dir() and (entry / binary).is_file():
            candidates.append(entry)
    if len(candidates) != 1:
        raise ValueError("Das Antigravity-Programm wurde im Archiv nicht gefunden.")
    app_root = candidates[0]
    if not (app_root / marker).is_file():
        raise ValueError(f"Das Archiv wirkt unvollständig ({marker} fehlt).")
    return app_root


def download_file(url: str, dest: Path | str, timeout: int = 120,
                  progress=None, url_ok=None) -> Path:
    """Lädt ein Update-Archiv; standardmäßig nur offizielle Antigravity-URLs."""
    check = url_ok if url_ok is not None else valid_antigravity_url
    if not check(url):
        raise ValueError("Ungültige Downloadadresse.")
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={
        "User-Agent": "Kernwacht/2.2 (app update)",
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


def _install_tree(archive: Path | str, target_dir: Path | str, binary: str,
                  extra_file: tuple[str, str] | None = None) -> None:
    """Tauscht eine Electron-App sicher aus; bei Fehler wird zurückgerollt."""
    if not valid_electron_binary_name(binary):
        raise ValueError("Ungültiger Programmname.")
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
        app_root = safe_extract_tar(archive, extract_dir, binary=binary)
        if not (app_root / binary).is_file():
            raise ValueError("Das Programm fehlt im Archiv.")

        backup_moved = True
        for entry in list(target.iterdir()):
            if entry.name in (stage.name, old.name):
                continue
            os.replace(entry, old / entry.name)
        for entry in list(app_root.iterdir()):
            dest = target / entry.name
            os.replace(entry, dest)
            moved_new.append(dest)
        if extra_file is not None:
            (target / extra_file[0]).write_text(extra_file[1], encoding="utf-8")
        if not (target / binary).is_file():
            raise RuntimeError("Die neue Programmdatei fehlt nach dem Austausch.")
        try:
            os.chmod(target / binary, 0o755)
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
            if extra_file is not None:
                try:
                    written = target / extra_file[0]
                    if written.exists():
                        written.unlink()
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


def install_antigravity_archive(archive: Path | str, build: str,
                                target_dir: Path | str) -> None:
    """Aktualisiert Google Antigravity (offizielles Archiv, mit Build-Datei)."""
    if not valid_antigravity_build(build):
        raise ValueError("Ungültiger Build-Name.")
    _install_tree(archive, target_dir, "antigravity",
                  extra_file=(".installed_build", build + "\n"))
    _sync_antigravity_bin_link(Path(target_dir))


def install_electron_archive(archive: Path | str, target_dir: Path | str,
                             binary: str) -> None:
    """Aktualisiert eine beschreibbare Electron-App aus einem tar.gz."""
    _install_tree(archive, target_dir, binary)


def stage_electron_archive(archive: Path | str, appkey: str, version: str,
                           binary: str) -> Path:
    """Entpackt geprüft in den Bereitstellungsordner für den Root-Schritt.

    Ergebnis: <cache>/stage-<appkey>-<version>/app – genau diesen Pfad liest
    der Helfer (openwhispr-install) und tauscht ihn gegen /opt/OpenWhispr.
    Als Root wird nichts entpackt; nur der fertige Baum wird verschoben.
    """
    if appkey not in ("openwhispr", "generic"):
        raise ValueError("Unbekannte App-Kennung.")
    if not valid_version_string(version):
        raise ValueError("Ungültige Version.")
    if not valid_electron_binary_name(binary):
        raise ValueError("Ungültiger Programmname.")
    stage_root = electron_stage_dir(appkey, version)
    if stage_root.exists():
        shutil.rmtree(stage_root)
    extract_dir = stage_root / "extract"
    extract_dir.mkdir(parents=True)
    try:
        app_root = safe_extract_tar(archive, extract_dir, binary=binary)
        final = stage_root / "app"
        if app_root.resolve() == extract_dir.resolve():
            os.replace(extract_dir, final)
        else:
            os.replace(app_root, final)
            shutil.rmtree(extract_dir, ignore_errors=True)
    except Exception:
        shutil.rmtree(stage_root, ignore_errors=True)
        raise
    if not (final / binary).is_file() or not (final / "resources" / "app.asar").is_file():
        shutil.rmtree(stage_root, ignore_errors=True)
        raise ValueError("Das Archiv wirkt unvollständig.")
    return final


# --------------------------------------------------------------- llama.cpp --

def _run_step(args: list[str], label: str, timeout: int = 1800) -> None:
    """Führt einen Baustein ohne Shell aus; Fehler zeigen die letzten Zeilen."""
    print(label, flush=True)
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        tail = "\n".join(((r.stdout or "") + "\n" + (r.stderr or "")).splitlines()[-25:])
        raise RuntimeError(f"{label} fehlgeschlagen." + (f"\n{tail}" if tail else ""))


LLAMA_REPO_URL = "https://github.com/ggml-org/llama.cpp.git"


def llama_lib_dir() -> Path:
    """Fester Ablageort der llama.cpp-Bauten (Befehle werden nach ~/.local/bin verlinkt)."""
    return Path.home() / ".local" / "lib" / "llama.cpp"


def _install_llama_artifacts(build_bin: Path, lib_dir: Path, bin_dir: Path) -> list[str]:
    """Installiert Bauartefakte flach nach lib_dir und verlinkt llama-Befehle in bin_dir."""
    artifacts = [entry for entry in build_bin.iterdir()
                 if entry.name.startswith("llama-")
                 or entry.name.startswith("libggml")
                 or entry.name.startswith("libllama")
                 or entry.name.startswith("libmtmd")]
    if not any(entry.name == "llama-server" for entry in artifacts):
        raise RuntimeError("llama-server fehlt nach dem Bau.")
    lib_dir.mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".kernwacht-llama-", dir=str(lib_dir)))
    try:
        for entry in artifacts:
            dest = stage / entry.name
            if entry.is_symlink():
                dest.symlink_to(os.readlink(entry))
            else:
                shutil.copy2(entry, dest)
        for entry in list(stage.iterdir()):
            os.replace(entry, lib_dir / entry.name)
            if entry.name.startswith("llama-"):
                try:
                    os.chmod(lib_dir / entry.name, 0o755)
                except OSError:
                    pass
                link = bin_dir / entry.name
                if link.exists() or link.is_symlink():
                    link.unlink()
                link.symlink_to(os.path.relpath(lib_dir / entry.name, bin_dir))
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return sorted(e.name for e in artifacts if e.name.startswith("llama-"))


def install_llamacpp(sha: str) -> None:
    """Baut llama.cpp in der festen Fassung <sha> und installiert nach ~/.local/bin."""
    if not valid_llama_sha(sha):
        raise ValueError("Ungültiger Commit.")
    git = shutil.which("git")
    cmake = shutil.which("cmake")
    if not git or not cmake:
        raise RuntimeError("Für den Bau fehlen git oder cmake auf diesem System.")
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    cache = _cache_base()
    cache.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="llama-", dir=str(cache)))
    try:
        src = work / "src"
        build = work / "build"
        _run_step([git, "init", "-q", str(src)], "Bereite Quellcode-Ordner vor …", timeout=120)
        _run_step([git, "-C", str(src), "remote", "add", "origin", LLAMA_REPO_URL],
                  "Verbinde mit GitHub …", timeout=120)
        _run_step([git, "-C", str(src), "fetch", "--depth", "1", "origin", sha],
                  "Lade festen Commit herunter …", timeout=900)
        _run_step([git, "-C", str(src), "checkout", "-q", "FETCH_HEAD"],
                  "Stelle feste Fassung bereit …", timeout=300)
        print("Baue llama.cpp (das kann einige Minuten dauern) …", flush=True)
        cfg = [cmake, "-S", str(src), "-B", str(build), "-DCMAKE_BUILD_TYPE=Release"]
        r = subprocess.run(cfg + ["-DGGML_VULKAN=ON"], capture_output=True,
                           text=True, timeout=900)
        if r.returncode != 0:
            print("Vulkan nicht verfügbar – baue ohne Vulkan weiter …", flush=True)
            shutil.rmtree(build, ignore_errors=True)
            _run_step(cfg, "CMake-Einrichtung (ohne Vulkan)", timeout=900)
        _run_step([cmake, "--build", str(build), "-j", str(os.cpu_count() or 4)],
                  "Kompilieren läuft …", timeout=3600)
        bindir = build / "bin"
        if not bindir.is_dir():
            raise RuntimeError("Der Bau hat keine Programme erzeugt.")
        _install_llama_artifacts(bindir, llama_lib_dir(), bin_dir)
        try:
            active = subprocess.run(
                ["systemctl", "--user", "is-active", "--quiet", "llama-server.service"],
                capture_output=True, text=True, timeout=60)
            if active.returncode == 0:
                print("Starte llama-server-Dienst neu …", flush=True)
                subprocess.run(["systemctl", "--user", "restart", "llama-server.service"],
                               capture_output=True, text=True, timeout=180)
        except Exception:  # noqa: BLE001 – Dienst-Neustart ist optional
            pass
        print("llama.cpp wurde aktualisiert.", flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install_appimage_zsync(zsync_path: str) -> None:
    """Aktualisiert ein AppImage über seine .zsync-Datei (Delta-Download)."""
    if not valid_zsync_path(zsync_path):
        raise ValueError("Ungültige .zsync-Datei.")
    exe = shutil.which("zsync") or shutil.which("zsyncupdate")
    if not exe:
        raise RuntimeError("Das Programm „zsync“ fehlt auf diesem System.")
    zp = Path(zsync_path)
    label = zp.name[: -len(".zsync")] if zp.name.endswith(".zsync") else zp.name
    print(f"Aktualisiere {label} …", flush=True)
    r = subprocess.run([exe, zp.name], cwd=str(zp.parent), capture_output=True,
                       text=True, timeout=1800)
    if r.returncode != 0:
        tail = "\n".join(((r.stdout or "") + "\n" + (r.stderr or "")).splitlines()[-15:])
        raise RuntimeError("AppImage-Aktualisierung fehlgeschlagen."
                           + (f"\n{tail}" if tail else ""))
    print("AppImage-Aktualisierung fertig.", flush=True)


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


def _electron_url_ok(url: str, repo: str) -> bool:
    if repo:
        parts = repo.split("/")
        if len(parts) != 2:
            return False
        return valid_github_release_url(url, parts[0], parts[1])
    return valid_generic_tar_url(url)


def _make_work(prefix: str) -> Path | None:
    try:
        cache = _cache_base()
        cache.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=prefix, dir=str(cache)))
    except OSError as exc:
        print(f"Arbeitsordner konnte nicht angelegt werden: {exc}",
              file=sys.stderr, flush=True)
        return None


def _progress_printer():
    def report(got: int, total: int) -> None:
        if total:
            print(f"  {int(got * 100 / total)} % geladen", flush=True)
    return report


def install_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Aktualisiert eigenständige Apps für Kernwacht.",
    )
    parser.add_argument("--app", required=True)
    parser.add_argument("--url", default="")
    parser.add_argument("--build", default="")
    parser.add_argument("--dir", default="")
    parser.add_argument("--version", default="")
    parser.add_argument("--sha", default="")
    parser.add_argument("--repo", default="")
    parser.add_argument("--binary", default="")
    parser.add_argument("--appkey", default="")
    parser.add_argument("--zsync", default="")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 2)

    def fail2(msg: str) -> int:
        print(msg, file=sys.stderr, flush=True)
        return 2

    try:
        if args.app == "antigravity":
            if not valid_antigravity_url(args.url):
                return fail2("Ungültige Downloadadresse.")
            if not valid_antigravity_build(args.build):
                return fail2("Ungültiger Build-Name.")
            if not valid_antigravity_target(args.dir):
                return fail2("Ungültiger Installationsordner.")
            target = Path(args.dir)
            if not target.is_dir():
                print(f"Installationsordner fehlt: {target}", file=sys.stderr, flush=True)
                return 1
            if not os.access(target, os.W_OK):
                print(f"Keine Schreibrechte für {target}.", file=sys.stderr, flush=True)
                return 1
            work = _make_work("antigravity-")
            if work is None:
                return 1
            label = args.build.split("-", 1)[0]
            try:
                print(f"Lade Google Antigravity {label} herunter …", flush=True)
                download_file(args.url, work / "Antigravity.tar.gz",
                              progress=_progress_printer())
                print("Installiere Aktualisierung …", flush=True)
                install_antigravity_archive(work / "Antigravity.tar.gz", args.build, target)
                print(f"Google Antigravity wurde auf {label} aktualisiert.", flush=True)
                return 0
            finally:
                shutil.rmtree(work, ignore_errors=True)

        if args.app == "electron":
            if not _electron_url_ok(args.url, args.repo):
                return fail2("Ungültige Downloadadresse.")
            if not valid_electron_binary_name(args.binary):
                return fail2("Ungültiger Programmname.")
            if not valid_electron_target(args.dir):
                return fail2("Ungültiger Installationsordner.")
            target = Path(args.dir)
            if not target.is_dir() or not (target / "resources" / "app.asar").is_file():
                print("Installationsordner wirkt unvollständig.", file=sys.stderr, flush=True)
                return 1
            if not os.access(target, os.W_OK):
                print(f"Keine Schreibrechte für {target}.", file=sys.stderr, flush=True)
                return 1
            work = _make_work("electron-")
            if work is None:
                return 1
            try:
                print("Lade Aktualisierung herunter …", flush=True)
                archive = work / "app.tar.gz"
                download_file(args.url, archive, progress=_progress_printer(),
                              url_ok=lambda u: _electron_url_ok(u, args.repo))
                print("Installiere Aktualisierung …", flush=True)
                install_electron_archive(archive, target, args.binary)
                label = args.version or Path(args.dir).name
                print(f"App wurde aktualisiert ({label}).", flush=True)
                return 0
            finally:
                shutil.rmtree(work, ignore_errors=True)

        if args.app == "electron-stage":
            if args.appkey not in ("openwhispr", "generic"):
                return fail2("Unbekannte App-Kennung.")
            # Bereitstellung für den Root-Schritt: nur GitHub-Release-URLs des
            # angegebenen Repos zulassen, niemals beliebige HTTPS-Hosts.
            if not args.repo or not _electron_url_ok(args.url, args.repo):
                return fail2("Ungültige Downloadadresse.")
            if not valid_version_string(args.version):
                return fail2("Ungültige Version.")
            if not valid_electron_binary_name(args.binary):
                return fail2("Ungültiger Programmname.")
            work = _make_work("electron-stage-")
            if work is None:
                return 1
            try:
                print(f"Lade neue Fassung {args.version} herunter …", flush=True)
                archive = work / "app.tar.gz"
                download_file(args.url, archive, progress=_progress_printer(),
                              url_ok=lambda u: _electron_url_ok(u, args.repo))
                print("Bereite Installation vor (Entpacken und Prüfen) …", flush=True)
                final = stage_electron_archive(archive, args.appkey, args.version, args.binary)
                print(f"Vorbereitet: {final}", flush=True)
                return 0
            finally:
                shutil.rmtree(work, ignore_errors=True)

        if args.app == "llamacpp":
            if not valid_llama_sha(args.sha):
                return fail2("Ungültiger Commit.")
            print("Aktualisiere llama.cpp …", flush=True)
            install_llamacpp(args.sha)
            return 0

        if args.app == "appimage":
            if not valid_zsync_path(args.zsync):
                return fail2("Ungültige .zsync-Datei.")
            install_appimage_zsync(args.zsync)
            return 0

        return fail2("Unbekannte App.")
    except Exception as exc:  # noqa: BLE001 – CLI meldet verständlich statt Traceback
        print(f"Update fehlgeschlagen: {exc}", file=sys.stderr, flush=True)
        return 1
