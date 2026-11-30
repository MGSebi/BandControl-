"""Meta sign-in and the band ownership HTTP exchanges.

Port of Kinesis MetaAuth.swift / MetaPairClient.swift / MetaLoginView.swift.

The sign-in runs in your normal web browser on auth.meta.com: you type your
password only into Meta's own page. When it finishes, Meta redirects to
`fb-viewapp://frl_login?...`. BandControl registers itself for that link
(HKEY_CURRENT_USER, no admin rights) just for the sign-in and removes the
registration again afterwards. Only the resulting session token is kept,
encrypted with Windows DPAPI.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import random
import sys
import time
import uuid
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests

from .config import app_dir
from .protocol.ceremony import PairData, PairRequestData

log = logging.getLogger("bandcontrol.meta")

# Meta's own public client identifiers (the same in every copy of Meta's apps; not secrets).
FRL_CLIENT = "FRL|388177446008673|083800dd7efbbd42eab18c9886d79c18"
AR_CLIENT = "AR|306760944872162|a919421a55a8ea18080ab2f10f57f1be"
HW_CLIENT = "HW|1312539125771114|98588f106d5d542adbf590619ca071fe"
TOKENS_QUERY_URL = "https://meta.graph.meta.com/webview_tokens_query"
BLOBS_DECRYPT_URL = "https://meta.graph.meta.com/webview_blobs_decrypt"
LOGIN_URL = "https://ar-genai.graph.meta.com/login"
AUTH_ENTRY = ("https://auth.meta.com/?native_app_id=388177446008673&source_app_id=388177446008673"
              "&native_sso_etoken=")
HARDWARE_HOST = "https://graph.facebook-hardware.com"
UNIVERSE = "ar"
CALLBACK_FILE = "login_callback.txt"
TIMEOUT = 30


class MetaAuthError(Exception):
    pass


class MetaSessionInvalidError(MetaAuthError):
    pass


@dataclass
class MetaSession:
    access_token: str
    user_id: str
    device_id: str
    obtained_at: float

    def to_dict(self) -> dict:
        return {"access_token": self.access_token, "user_id": self.user_id, "device_id": self.device_id,
                "universe": UNIVERSE, "obtained_at": self.obtained_at}

    @classmethod
    def from_dict(cls, value: dict | None) -> "MetaSession | None":
        if not value or value.get("universe") != UNIVERSE or not value.get("access_token") or not value.get("user_id"):
            return None
        return cls(value["access_token"], value["user_id"], value.get("device_id", ""), value.get("obtained_at", 0))


def make_lsd() -> str:
    return "S0." + "".join(str(random.randint(0, 9)) for _ in range(6))


def jazoest(lsd: str) -> str:
    return "2" + str(sum(ord(c) for c in lsd))


def expected_callback_token(native_sso_token: str) -> str:
    return hashlib.sha256(native_sso_token.encode()).hexdigest()[:16]


def callback_matches(token: str | None, native_sso_token: str) -> bool:
    return bool(token) and len(token) == 16 and hmac.compare_digest(token, expected_callback_token(native_sso_token))


def _check(response: requests.Response, what: str) -> dict:
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.status_code != 200 or not isinstance(data, dict):
        raise MetaAuthError(f"{what} fehlgeschlagen (HTTP {response.status_code}).")
    if "error" in data:
        error = data.get("error") or {}
        raise MetaAuthError(f"{what} fehlgeschlagen (Code {error.get('code', '-')}, "
                            f"Subcode {error.get('error_subcode', '-')}).")
    return data


def _post_multipart(url: str, fields: list[tuple[str, str]]) -> dict:
    files = [(name, (None, value)) for name, value in fields]
    response = requests.post(url, files=files, timeout=TIMEOUT,
                             headers={"Accept": "application/json", "Origin": "https://auth.meta.com"})
    return _check(response, "Meta-Anmeldung")


def tokens_query() -> tuple[str, str]:
    lsd = make_lsd()
    data = _post_multipart(TOKENS_QUERY_URL, [("access_token", FRL_CLIENT), ("lsd", lsd), ("jazoest", jazoest(lsd))])
    native, etoken = data.get("native_sso_token"), data.get("native_sso_etoken")
    if not native or not etoken:
        raise MetaAuthError("Meta hat keine Anmelde-Tokens geliefert. Bitte nochmal versuchen.")
    return native, etoken


def decrypt_blob(blob: str, request_token: str) -> str:
    lsd = make_lsd()
    data = _post_multipart(BLOBS_DECRYPT_URL, [("blob", blob), ("request_token", request_token),
                                               ("access_token", FRL_CLIENT), ("lsd", lsd), ("jazoest", jazoest(lsd))])
    token = data.get("access_token")
    if not token:
        raise MetaAuthError("Meta hat die Anmeldung nicht bestätigt. Bitte nochmal versuchen.")
    return token


def ar_login(frl_access_token: str) -> MetaSession:
    device_id = str(uuid.uuid4()).upper()
    fields = {"frl_access_token": frl_access_token, "logging_session_id": str(uuid.uuid4()).upper(),
              "format": "json", "device_id": device_id, "generate_session_cookies": "1",
              "generate_analytics_claim": "1", "method": "POST"}
    response = requests.post(LOGIN_URL, data=fields, timeout=TIMEOUT,
                             headers={"Authorization": "OAuth " + AR_CLIENT, "Accept": "application/json"})
    data = _check(response, "Meta-Anmeldung")
    token, user_id = data.get("access_token"), data.get("user_id")
    if not token or not user_id:
        raise MetaAuthError("Meta hat keine Konto-Sitzung geliefert. Bitte nochmal versuchen.")
    return MetaSession(token, str(user_id), device_id, time.time())


# -- fb-viewapp:// link handler (Windows registry, current user only) ------------------------

def _launcher_command() -> str:
    if getattr(sys, "frozen", False):  # installed BandControl.exe
        return f'"{sys.executable}" callback "%1"'
    root = Path(__file__).resolve().parents[1]
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else python
    return f'"{exe}" "{root / "BandControl.pyw"}" callback "%1"'


class LinkHandler:
    KEY = r"Software\Classes\fb-viewapp"

    def __init__(self):
        self._previous: str | None = None
        self._installed = False

    def install(self) -> None:
        if sys.platform != "win32":
            return
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.KEY + r"\shell\open\command") as key:
                self._previous = winreg.QueryValue(key, None)
        except OSError:
            self._previous = None
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.KEY) as key:
            winreg.SetValue(key, None, winreg.REG_SZ, "URL:fb-viewapp")
            winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.KEY + r"\shell\open\command") as key:
            winreg.SetValue(key, None, winreg.REG_SZ, _launcher_command())
        self._installed = True

    def remove(self) -> None:
        if sys.platform != "win32" or not self._installed:
            return
        import winreg
        try:
            if self._previous is not None:
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.KEY + r"\shell\open\command") as key:
                    winreg.SetValue(key, None, winreg.REG_SZ, self._previous)
            else:
                for sub in (r"\shell\open\command", r"\shell\open", r"\shell", ""):
                    try:
                        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, self.KEY + sub)
                    except OSError:
                        pass
        finally:
            self._installed = False


def write_callback(url: str) -> None:
    """Called by the link handler process: hand the URL to the waiting app."""
    (app_dir() / CALLBACK_FILE).write_text(url, encoding="utf-8")


def _start_login_window(url: str):
    """The embedded sign-in window (login_window.py) as a child process, or None if it can't start."""
    if sys.platform != "win32":
        return None
    import subprocess
    from .login_window import command
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # the new window may take the foreground
    except Exception:
        pass
    try:
        return subprocess.Popen(command(url), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except OSError:
        log.exception("Anmeldefenster nicht gestartet")
        return None


def sign_in(ask: callable = input, timeout: float = 600, cancel=None, on_url=None,
            use_window: bool = True) -> MetaSession:
    """Interactive Meta sign-in. Blocks until done.

    Normally in BandControl's own sign-in window (WebView2), which catches Meta's fb-viewapp:// callback
    itself. If that window can't run, the default browser plus a temporary fb-viewapp link handler.
    `cancel` is an optional threading.Event that aborts the wait; `on_url` receives the sign-in link.
    """
    from .login_window import EXIT_UNAVAILABLE
    native, etoken = tokens_query()
    callback_path = app_dir() / CALLBACK_FILE
    callback_path.unlink(missing_ok=True)
    url = AUTH_ENTRY + etoken
    if on_url:
        on_url(url)
    handler = LinkHandler()
    window = _start_login_window(url) if use_window else None
    browser = window is None

    def open_browser():
        log.info("Meta-Anmeldung im Standardbrowser")
        handler.install()
        print("\n  Im Browser öffnet sich jetzt die Anmeldeseite von Meta (auth.meta.com).")
        print("  Fragt der Browser am Ende, ob er 'fb-viewapp' / BandControl öffnen darf: 'Öffnen'.")
        print(f"  Falls sich nichts öffnet, diesen Link in den Browser kopieren:\n  {url}\n")
        webbrowser.open(url)

    try:
        if browser:
            open_browser()
        else:
            log.info("Meta-Anmeldung im eigenen Anmeldefenster")
        deadline = time.monotonic() + timeout
        callback = None
        while time.monotonic() < deadline:
            if cancel is not None and cancel.is_set():
                raise MetaAuthError("Anmeldung abgebrochen.")
            if callback_path.exists():
                callback = callback_path.read_text(encoding="utf-8").strip()
                callback_path.unlink(missing_ok=True)
                break
            if window is not None and window.poll() is not None:
                code, window = window.returncode, None
                if callback_path.exists():
                    continue
                if code == EXIT_UNAVAILABLE:
                    log.warning("Anmeldefenster nicht verfügbar - weiche auf den Browser aus")
                    open_browser()
                else:
                    raise MetaAuthError("Anmeldung abgebrochen.")
            time.sleep(0.3)
        if callback is None:
            raise MetaAuthError("Die Anmeldung wurde nicht abgeschlossen (Zeitlimit).")
    finally:
        handler.remove()
        if window is not None and window.poll() is None:
            window.terminate()
    log.info("Rückgabe von Meta erhalten, prüfe Anmeldung")
    query = parse_qs(urlparse(callback).query)
    token = (query.get("token") or [None])[0]
    blob = (query.get("blob") or [None])[0]
    if not blob or not callback_matches(token, native):
        log.warning("Rückgabe passt nicht (token %s, blob %s)", "da" if token else "fehlt",
                    "da" if blob else "fehlt")
        raise MetaAuthError("Meta hat diese Anmeldung nicht bestätigt. Bitte nochmal versuchen.")
    return ar_login(decrypt_blob(blob, native))


# -- ownership exchanges ---------------------------------------------------------------------

def additional_data(nonce: bytes, app_public_key: bytes, secondary_cert_b64: str) -> str:
    # Built by hand, exactly as Kinesis does, so the server sees the same JSON shape.
    return ('{"device_nonce":"' + base64.b64encode(nonce).decode() + '",'
            '"app_pubkey":"' + base64.b64encode(app_public_key).decode() + '",'
            '"secondary_cert":"' + secondary_cert_b64 + '"}')


class PairClient:
    def __init__(self, session: MetaSession):
        self.session = session

    def _execute(self, route: str, fields: list[tuple[str, str]]) -> dict:
        response = requests.post(f"{HARDWARE_HOST}/{route}", data=fields, timeout=TIMEOUT,
                                 headers={"Accept": "application/json"})
        try:
            data = response.json()
        except ValueError:
            data = None
        error = data.get("error") if isinstance(data, dict) else None
        if response.status_code in (401, 403) or (isinstance(error, dict) and error.get("code") == 190):
            raise MetaSessionInvalidError("Die Meta-Sitzung ist abgelaufen. Bitte neu anmelden.")
        if response.status_code != 200 or not isinstance(data, dict):
            raise MetaAuthError(f"Der Meta-Kopplungsdienst ist fehlgeschlagen (HTTP {response.status_code}).")
        if error is not None:
            code = error.get("code", "-") if isinstance(error, dict) else "-"
            raise MetaAuthError(f"Der Meta-Kopplungsdienst hat abgelehnt (Code {code}).")
        return data

    def _base(self) -> list[tuple[str, str]]:
        return [("access_token", HW_CLIENT), ("user_access_token", self.session.access_token),
                ("user_token_universe", UNIVERSE), ("pair_protocol_version", "3")]

    def pair_request(self, data: PairRequestData) -> tuple[bytes, str]:
        identity = data.identity
        fields = self._base() + [
            ("device_cert", base64.b64encode(identity.device_certificate).decode()),
            ("serial_number", identity.serial),
            ("additional_data", additional_data(data.nonce, data.app_public_key,
                                                base64.b64encode(identity.secondary_certificate).decode())),
        ]
        result = self._execute("pair_request", fields)
        receipt = result.get("pending_ownership_receipt")
        try:
            signature = base64.b64decode(result.get("receipt_signature") or "", validate=True)
        except ValueError:
            signature = b""
        if not receipt or not signature:
            raise MetaAuthError("Der Kopplungsdienst hat keinen Beleg geliefert. Bitte nochmal versuchen.")
        return signature, receipt

    def pair(self, data: PairData) -> tuple[bytes, str, bytes | None]:
        fields = self._base() + [
            ("device_pending_ownership_receipt", data.receipt),
            ("device_pending_ownership_receipt_signature", base64.b64encode(data.signature).decode()),
        ]
        result = self._execute("pair", fields)
        receipt = result.get("final_ownership_receipt")
        try:
            signature = base64.b64decode(result.get("receipt_signature") or "", validate=True)
        except ValueError:
            signature = b""
        if not receipt or not signature:
            raise MetaAuthError("Der Kopplungsdienst hat keinen finalen Beleg geliefert. Bitte nochmal versuchen.")
        return signature, receipt, device_key(result) or device_key_in_receipt(receipt)


def device_key(data: dict) -> bytes | None:
    extra = data.get("additional_data")
    if not isinstance(extra, dict):
        return None
    try:
        key = base64.b64decode(extra.get("device_ec_public_key") or "", validate=True)
        return key or None
    except ValueError:
        return None


def device_key_in_receipt(receipt: str) -> bytes | None:
    try:
        return device_key(json.loads(receipt))
    except (ValueError, TypeError):
        return None
