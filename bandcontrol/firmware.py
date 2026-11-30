"""Downloads Realtek Bluetooth firmware for Bumble (needed by sticks like the TP-Link UB500).

Replaces `bumble-rtk-fw-download`, whose entry point is broken in some Bumble releases.
Source: the official linux-firmware repository on kernel.org.
"""

from __future__ import annotations

import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

SOURCE = "https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/rtl_bt"


def _download(name: str) -> bytes:
    request = urllib.request.Request(f"{SOURCE}/{name}", headers={"User-Agent": "BandControl"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def bundled_dir() -> Path | None:
    """Firmware shipped with the installed app (see packaging/BandControl.spec)."""
    base = getattr(sys, "_MEIPASS", None)
    path = Path(base) / "firmware" if base else Path(__file__).resolve().parents[1] / "build" / "firmware"
    return path if path.is_dir() and any(path.iterdir()) else None


def use_bundled() -> None:
    """Point Bumble at the shipped firmware unless the user set a directory."""
    path = bundled_dir()
    if path is not None:
        os.environ.setdefault("BUMBLE_RTK_FIRMWARE_DIR", str(path))


def download_all(force: bool = False, directory: Path | None = None) -> int:
    from bumble.drivers import rtk

    directory = Path(directory) if directory else rtk.rtk_firmware_dir()
    directory.mkdir(parents=True, exist_ok=True)
    print(f"Realtek-Firmware nach {directory}")
    count = 0
    for info in rtk.Driver.DRIVER_INFOS:
        names = [info.fw_name] + ([info.config_name] if info.config_name else [])
        for name in names:
            target = directory / name
            if target.exists() and not force:
                continue
            try:
                target.write_bytes(_download(name))
                count += 1
                print(f"  {name}")
            except urllib.error.HTTPError as error:
                if name == info.fw_name or info.config_needed:
                    print(f"  {name}: nicht verfügbar ({error.code})")
            except OSError as error:
                print(f"  {name}: Fehler ({error})")
    print(f"{count} Dateien geladen.")
    return count
