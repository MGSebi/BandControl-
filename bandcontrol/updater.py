"""Updates from GitHub releases.

A release with tag `v0.3.0` and an asset `BandControl-Setup-0.3.0.exe` is an update. The setup is
downloaded to %TEMP%, checked against the SHA-256 digest GitHub reports for the asset (or a
`<asset>.sha256` file next to it), then started silently; it closes BandControl, installs over the
old version (settings in %APPDATA% stay) and starts it again.
"""

from __future__ import annotations

import hashlib
import logging
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

from . import __version__

log = logging.getLogger("bandcontrol.updater")

# Default GitHub repository ("owner/name") that publishes releases. Can be overridden in config.json
# under updates.repo, so a fork can update from its own releases.
DEFAULT_REPO = "MGSebi/BandControl-"
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "BandControl-Updater"}


class UpdateError(Exception):
    pass


@dataclass
class Release:
    version: str
    notes: str
    page: str
    asset_name: str
    asset_url: str
    size: int
    sha256: str | None
    checksum_url: str | None = None


def parse_version(text: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", text.split("-")[0])
    return tuple(int(n) for n in numbers[:4]) or (0,)


def is_newer(candidate: str, current: str = __version__) -> bool:
    return parse_version(candidate) > parse_version(current)


def can_install() -> bool:
    """Only the installed exe can update itself; a source checkout updates with git."""
    return bool(getattr(sys, "frozen", False)) and sys.platform == "win32"


def latest_release(repo: str, session=requests) -> Release | None:
    if not repo or "/" not in repo:
        raise UpdateError("Keine Update-Quelle eingetragen (Einstellungen → Updates).")
    try:
        response = session.get(f"https://api.github.com/repos/{repo}/releases/latest", headers=HEADERS, timeout=15)
    except requests.RequestException as error:
        raise UpdateError(f"Keine Verbindung zu GitHub ({error.__class__.__name__}).") from error
    if response.status_code == 404:
        raise UpdateError(f"Kein Release in {repo} gefunden – das Repository ist privat oder hat noch kein "
                          "Release. Updates gehen nur aus einem öffentlichen Repository.")
    if response.status_code != 200:
        raise UpdateError(f"GitHub antwortet mit Status {response.status_code}.")
    data = response.json()
    tag = str(data.get("tag_name", ""))
    assets = data.get("assets") or []
    setup = next((a for a in assets if str(a.get("name", "")).lower().endswith(".exe")
                  and "setup" in str(a.get("name", "")).lower()), None)
    if setup is None:
        return None
    digest = str(setup.get("digest") or "")
    checksum = next((a for a in assets if a.get("name") == f"{setup['name']}.sha256"), None)
    return Release(version=tag.lstrip("vV"), notes=str(data.get("body") or ""), page=str(data.get("html_url", "")),
                   asset_name=setup["name"], asset_url=setup["browser_download_url"], size=int(setup.get("size", 0)),
                   sha256=digest[7:].lower() if digest.startswith("sha256:") else None,
                   checksum_url=checksum["browser_download_url"] if checksum else None)


def check(repo: str, current: str = __version__) -> Release | None:
    """The newest release if it is newer than `current`, else None."""
    release = latest_release(repo)
    if release and is_newer(release.version, current):
        return release
    return None


def download(release: Release, progress: Callable[[float], None] = lambda fraction: None,
             session=requests, directory: Path | None = None) -> Path:
    expected = release.sha256
    if expected is None and release.checksum_url:
        try:
            text = session.get(release.checksum_url, headers=HEADERS, timeout=15).text
            expected = text.split()[0].lower()
        except (requests.RequestException, IndexError) as error:
            raise UpdateError("Prüfsumme des Updates nicht lesbar.") from error
    if not expected or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise UpdateError("Das Update hat keine Prüfsumme - aus Sicherheitsgründen nicht installiert.")
    target = Path(directory or tempfile.gettempdir()) / release.asset_name
    digest = hashlib.sha256()
    done = 0
    try:
        with session.get(release.asset_url, headers={"User-Agent": HEADERS["User-Agent"]}, stream=True,
                         timeout=30) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length") or release.size or 0)
            with open(target, "wb") as handle:
                for chunk in response.iter_content(256 * 1024):
                    handle.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if total:
                        progress(min(1.0, done / total))
    except requests.RequestException as error:
        target.unlink(missing_ok=True)
        raise UpdateError(f"Download fehlgeschlagen ({error.__class__.__name__}).") from error
    if digest.hexdigest() != expected:
        target.unlink(missing_ok=True)
        raise UpdateError("Prüfsumme stimmt nicht - Download beschädigt oder manipuliert.")
    progress(1.0)
    log.info("Update %s geladen und geprüft: %s", release.version, target)
    return target


def launch_installer(path: Path) -> None:
    """Start the setup silently. The caller quits right after; the setup waits for that."""
    if not can_install():
        raise UpdateError("Updates installieren geht nur in der installierten Version.")
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                     creationflags=flags, close_fds=True)
