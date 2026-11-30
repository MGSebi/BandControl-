"""Secrets on disk, encrypted for the current Windows user with DPAPI.

Holds the band owner key (identity.bin) and the Meta session (meta_session.bin)
under %APPDATA%\\BandControl. On other systems (tests) the files are only
protected by file permissions.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import sys
from pathlib import Path

from .config import app_dir
from .protocol import keys
from .protocol.ceremony import EnrollmentIdentity

log = logging.getLogger("bandcontrol.storage")

if sys.platform == "win32":
    from ctypes import wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    def _call(function, data: bytes, *extra) -> bytes:
        # Keep the input buffer referenced for the whole call.
        buffer = ctypes.create_string_buffer(data, len(data))
        blob_in = _BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
        blob_out = _BLOB()
        if not function(ctypes.byref(blob_in), *extra, None, None, None, 0, ctypes.byref(blob_out)):
            raise OSError(ctypes.get_last_error(), f"{function.__name__} failed")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)

    def _protect(data: bytes) -> bytes:
        return _call(_crypt32.CryptProtectData, data, "BandControl")

    def _unprotect(data: bytes) -> bytes:
        return _call(_crypt32.CryptUnprotectData, data, None)
else:
    def _protect(data: bytes) -> bytes:
        return data

    def _unprotect(data: bytes) -> bytes:
        return data


class SecretStore:
    def __init__(self, directory: Path | None = None):
        self.directory = directory or app_dir()

    def _path(self, name: str) -> Path:
        return self.directory / name

    def save(self, name: str, value: dict) -> None:
        path = self._path(name)
        temp = path.with_suffix(".tmp")
        temp.write_bytes(_protect(json.dumps(value).encode("utf-8")))
        if sys.platform != "win32":
            os.chmod(temp, 0o600)
        temp.replace(path)

    def load(self, name: str) -> dict | None:
        path = self._path(name)
        if not path.exists():
            return None
        try:
            return json.loads(_unprotect(path.read_bytes()).decode("utf-8"))
        except Exception:
            log.warning("%s konnte nicht gelesen werden und wird ignoriert", name)
            return None

    def delete(self, name: str) -> None:
        try:
            self._path(name).unlink()
        except FileNotFoundError:
            pass

    # -- band identity ----------------------------------------------------------

    def save_identity(self, identity: EnrollmentIdentity, band_name: str = "") -> None:
        value = {"app_key": keys.private_key_raw(identity.private_key).hex(), "band_name": band_name}
        if identity.band_public_key is not None:
            value["band_key"] = keys.public_point(identity.band_public_key).hex()
        self.save("identity.bin", value)

    def load_identity(self) -> EnrollmentIdentity | None:
        value = self.load("identity.bin")
        if not value:
            return None
        try:
            band_key = keys.public_key_from_point(bytes.fromhex(value["band_key"])) if value.get("band_key") else None
            return EnrollmentIdentity(keys.private_key_from_raw(bytes.fromhex(value["app_key"])), band_key)
        except Exception:
            log.warning("Gespeicherte Band-Identität ist ungültig")
            return None

    def forget_band(self) -> None:
        self.delete("identity.bin")
        self.delete("meta_session.bin")
        for name in ("bluetooth_keys.json",):
            self.delete(name)
