"""The main window as a web UI (WebView2 via pywebview): HTML/CSS in bandcontrol/webui, Python API below.

Threads: pywebview owns the main thread. JavaScript calls `Api` methods (pywebview runs each call on its
own thread). Python pushes state to the page from a small pusher thread (`window.bc.push(...)`), so the
Bluetooth thread never waits for the UI.
"""

from __future__ import annotations

import base64
import copy
import json
import logging
import sys
import threading
import time
from pathlib import Path

from . import __version__, updater
from .commands import CLICKS, STEP_TYPES, check_step
from .config import ACTION_GROUPS, ACTIONS, DEFAULTS, DIAL_MODES, GESTURES, KEY_LABELS, MOUSE_GESTURES
from .ui import app_state

log = logging.getLogger("bandcontrol.webui")

WEBUI = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "bandcontrol" / "webui"
if not WEBUI.exists():  # source checkout
    WEBUI = Path(__file__).resolve().parent / "webui"
BG = "#0a0b0e"
TITLES = {"connected": "Verbunden", "mouse": "Maus-Modus", "paused": "Pausiert", "error": "Problem",
          "offline": "Nicht verbunden"}
PHOTO = "band_photo.jpg"


def available() -> bool:
    """WebView2 + pywebview present (true on any current Windows 11)."""
    if sys.platform != "win32":
        return False
    try:
        from webview.platforms import winforms
        return bool(winforms._is_chromium())
    except Exception:
        log.debug("Web-Oberfläche nicht verfügbar", exc_info=True)
        return False


class Api:
    """Everything JavaScript may call. Attributes start with _ so pywebview does not expose them."""

    def __init__(self, window: "WebWindow"):
        self._w = window
        self._app = window.app

    # -- reading -------------------------------------------------------------------------------
    def get_static(self) -> dict:
        actions = {name: label for name, (label, _) in ACTIONS.items()}
        led = json.loads((WEBUI / "band.json").read_text(encoding="utf-8"))["led"] if (WEBUI / "band.json").exists() \
            else [0.58, 0.69]
        return {
            "version": __version__, "can_install": updater.can_install(), "data_dir": str(self._app.directory),
            "repo": self._w.repo(), "gestures": [[k, v[0], v[1]] for k, v in GESTURES.items()],
            "mouse_gestures": MOUSE_GESTURES, "actions": actions,
            "groups": [[group, [[name, ACTIONS[name][0]] for name in names]] for group, names in ACTION_GROUPS],
            "dial_modes": [[k, v] for k, v in DIAL_MODES.items()],
            "step_types": [[k, v[0], v[1]] for k, v in STEP_TYPES.items()],
            "clicks": [[k, v] for k, v in CLICKS.items()], "key_labels": KEY_LABELS, "led": led,
        }

    def ready(self) -> dict:
        self._w.page_ready.set()
        return self._w.snapshot(full=True)

    def get_state(self) -> dict:
        return self._w.snapshot(full=True)

    def check_combo(self, combo: str) -> str | None:
        from .actions import parse_combo
        try:
            parse_combo(combo)
            return None
        except ValueError as error:
            return str(error)

    def check_step(self, step: dict) -> str | None:
        return check_step(step)

    # -- band ----------------------------------------------------------------------------------
    def set_profile(self, pid: str) -> None:
        self._app.call(self._app.controller.set_profile, pid)

    def set_cursor(self, on: bool) -> None:
        self._app.call(self._app.controller.set_cursor, bool(on))

    def set_paused(self, on: bool) -> None:
        self._app.call(self._app.controller.set_paused, bool(on))

    def run_command(self, cid: str) -> bool:
        return self._app.run_command(cid)

    # -- settings ------------------------------------------------------------------------------
    def save_config(self, data: dict) -> dict:
        config = self._app.apply_config(data)
        return {"config": config.data, "rev": id(config), "problems": config.problems}

    def reset_settings(self) -> dict:
        fresh = copy.deepcopy(DEFAULTS)
        fresh["commands"] = copy.deepcopy(self._app.config.commands)
        fresh["updates"] = copy.deepcopy(self._app.config["updates"])
        return self.save_config(fresh)

    def set_autostart(self, on: bool) -> bool:
        try:
            self._app.set_autostart(bool(on))
        except OSError:
            log.exception("Autostart nicht geändert")
        return self._app.autostart_enabled()

    # -- setup ---------------------------------------------------------------------------------
    def sign_in(self) -> dict:
        done = threading.Event()
        result = {}

        def finished(ok, error):
            result.update(ok=ok, error=error)
            done.set()
        self._app.start_sign_in(finished)
        done.wait()
        return result

    def cancel_sign_in(self) -> None:
        self._app.cancel_sign_in()

    def sign_out(self) -> None:
        self._app.sign_out()

    def reset_band(self) -> None:
        self._app.reset_band()

    # -- files & links -------------------------------------------------------------------------
    def open_url(self, url: str) -> None:
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            import webbrowser
            webbrowser.open(url)

    def open_log(self) -> None:
        self._app.open_log()

    def open_folder(self) -> None:
        self._app.open_folder()

    def browse_file(self) -> str | None:
        import webview
        result = self._w.window.create_file_dialog(webview.FileDialog.OPEN, file_types=("Alle Dateien (*.*)",))
        return str(Path(result[0])) if result else None

    def choose_band_photo(self) -> dict | None:
        import webview
        result = self._w.window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("Bilder (*.png;*.jpg;*.jpeg;*.webp;*.heic)", "Alle Dateien (*.*)"))
        if not result:
            return None
        try:
            from PIL import Image, ImageOps
            with Image.open(result[0]) as image:
                image = ImageOps.exif_transpose(image).convert("RGB")
                side = min(image.size)  # centre square, the UI shows it with round corners
                left, top = (image.width - side) // 2, (image.height - side) // 2
                image = image.crop((left, top, left + side, top + side)).resize((1000, 1000), Image.LANCZOS)
                image.save(self._app.directory / PHOTO, quality=90)
        except Exception as error:  # noqa: BLE001 - shown to the user
            log.warning("Foto nicht übernommen: %s", error)
            return {"error": f"Das Bild konnte nicht geöffnet werden ({error.__class__.__name__})."}
        self._w.photo_cache = None
        self._w.request_refresh()
        return {"ok": True}

    def reset_band_photo(self) -> None:
        (self._app.directory / PHOTO).unlink(missing_ok=True)
        self._w.photo_cache = None
        self._w.request_refresh()

    # -- updates -------------------------------------------------------------------------------
    def check_update(self) -> dict:
        return self._w.check_update(quiet=False)

    def install_update(self) -> dict:
        return self._w.install_update()


class WebWindow:
    """Same interface as the CustomTkinter window, so App can use either."""

    def __init__(self, app, start_hidden: bool = False):
        import webview
        self.app = app
        self.has_tray = False
        self.page_ready = threading.Event()
        self.photo_cache: str | None = None
        self._refresh = threading.Event()
        self._gestures: list[str] = []
        self._lock = threading.Lock()
        self._closing = False
        self._hidden = start_hidden
        self._last_config = None
        self._hint_shown = False
        self.update = {"busy": False, "progress": 0.0, "status": "", "error": ""}
        self.api = Api(self)
        self.window = webview.create_window(
            "BandControl", str(WEBUI / "index.html"), js_api=self.api, width=1260, height=840, min_size=(1040, 700),
            background_color=BG, hidden=start_hidden, text_select=False)
        self.window.events.closing += self._on_closing
        self.window.events.shown += self._on_shown

    # -- interface used by App and the tray ---------------------------------------------------
    def post(self, function, *args) -> None:
        threading.Thread(target=function, args=args, daemon=True).start()

    def request_refresh(self) -> None:
        self._refresh.set()

    def gesture_seen(self, gesture: str) -> None:
        with self._lock:
            self._gestures.append(gesture)
        self._refresh.set()

    def show(self, page: str | None = None) -> None:
        if not self.page_ready.is_set() and self._hidden is False:
            return  # not started yet; the window opens visible anyway
        try:
            self.window.show()
            self.window.restore()
            self._hidden = False
            self._foreground()
            if page:
                self._js(f"window.bc && bc.show({json.dumps(page)})")
        except Exception:
            log.exception("Fenster konnte nicht angezeigt werden")

    def close(self) -> None:
        self._closing = True
        try:
            self.window.destroy()
        except Exception:
            pass

    def ask_repair(self) -> None:
        self.show()
        self._js("window.bc && bc.repair()")

    def mainloop(self) -> None:
        import webview
        threading.Thread(target=self._pusher, name="ui-push", daemon=True).start()
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(self.app.directory / "webview"))

    def update_available(self, release, quiet: bool = False) -> None:
        self.app.update_release = release
        self.request_refresh()
        if quiet and self.app.tray:
            self.app.tray.notify("Update verfügbar", f"BandControl {release.version} – ein Klick in der App genügt.")

    # -- window events -------------------------------------------------------------------------
    def _on_closing(self):
        if self._closing or not self.has_tray:
            if not self._closing:
                threading.Thread(target=self.app.quit, daemon=True).start()
            return True
        self._hidden = True
        threading.Thread(target=self.window.hide, daemon=True).start()
        if not self._hint_shown and self.app.tray:
            self._hint_shown = True
            self.app.tray.notify("BandControl läuft weiter", "Du findest BandControl im Infobereich unten rechts.")
        return False

    def _on_shown(self):
        """Dark, seamless title bar on Windows 11 (same colour as the page)."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            hwnd = self._hwnd()
            dwm = ctypes.windll.dwmapi
            on = ctypes.c_int(1)
            dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4)  # immersive dark mode
            color = ctypes.c_int(0x000E0B0A)  # COLORREF 0x00BBGGRR of #0a0b0e
            dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), 4)  # caption colour
            border = ctypes.c_int(0x00262320)
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), 4)  # border colour
            text = ctypes.c_int(0x00F5F3F3)
            dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text), 4)  # caption text
            round_corners = ctypes.c_int(2)
            dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_corners), 4)
        except Exception:
            log.debug("Titelleiste nicht angepasst", exc_info=True)

    def _hwnd(self) -> int:
        native = self.window.native
        return int(native.Handle.ToInt64())

    def _foreground(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            hwnd = self._hwnd()
            ctypes.windll.user32.ShowWindow(hwnd, 9)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception:
            log.debug("SetForegroundWindow fehlgeschlagen", exc_info=True)

    # -- state for the page ----------------------------------------------------------------------
    def repo(self) -> str:
        return (self.app.config["updates"].get("repo") or updater.DEFAULT_REPO).strip()

    def _photo(self) -> str | None:
        path = self.app.directory / PHOTO
        if not path.exists():
            return None
        if self.photo_cache is None:
            self.photo_cache = "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()
        return self.photo_cache

    def snapshot(self, full: bool = False) -> dict:
        app, c = self.app, self.app.controller
        state = app_state(app)
        title = TITLES[state] if not (state == "offline" and app.identity is None) else "Nicht eingerichtet"
        detail = app.error or c.status_text
        if c.connected and not app.error and detail.strip().lower() in ("verbunden", title.lower()):
            detail = "Bereit – deine Gesten werden umgesetzt."
        side = (c.profile_label + (f" · Akku {c.battery} %" if c.battery is not None else "")) if c.connected else detail
        release = app.update_release
        config = app.config
        snap = {
            "state": state, "title": title, "detail": detail, "side_detail": side[:100], "connected": c.connected,
            "cursor": c.cursor_on, "paused": c.paused, "battery": c.battery, "charging": c.charging, "hand": c.hand,
            "profile": c.profile, "last_action": c.last_action, "last_gesture": c.last_gesture,
            "setup": {"usb_ok": app.usb_state["ok"], "usb_detail": app.usb_state["detail"],
                      "signed_in": app.meta_session is not None, "signing_in": app.signing_in,
                      "paired": app.identity is not None,
                      "band_name": app.band_info().get("name") if app.identity is not None else ""},
            "autostart": app.autostart_enabled(), "band_photo": self._photo(),
            "update": {"version": release.version, "notes": release.notes, "page": release.page} if release else None,
            "update_busy": self.update["busy"], "update_progress": self.update["progress"],
            "update_status": self.update["status"], "update_error": self.update["error"],
            "rev": id(config),
        }
        if full or config is not self._last_config:
            snap["config"] = config.data
            self._last_config = config
        return snap

    def _js(self, script: str) -> None:
        if not self.page_ready.is_set() or self._closing:
            return
        try:
            self.window.evaluate_js(script)
        except Exception:
            log.debug("JavaScript-Aufruf fehlgeschlagen", exc_info=True)

    def _pusher(self) -> None:
        """Sends state changes and gestures to the page; also watches for a second start."""
        last_flag_check = 0.0
        while not self._closing:
            self._refresh.wait(0.5)
            if self._closing:
                break
            now = time.monotonic()
            if now - last_flag_check > 0.5:
                last_flag_check = now
                self._check_show_flag()
            if not self._refresh.is_set():
                continue
            self._refresh.clear()
            time.sleep(0.05)  # batch bursts of changes
            with self._lock:
                gestures, self._gestures = self._gestures, []
            try:
                self._js(f"window.bc && bc.push({json.dumps(self.snapshot())})")
                for gesture in gestures:
                    self._js(f"window.bc && bc.gesture({json.dumps(gesture)})")
            except Exception:
                log.exception("Oberfläche nicht aktualisiert")

    def _check_show_flag(self) -> None:
        flag = self.app.directory / "show.flag"
        try:
            if flag.exists():
                flag.unlink(missing_ok=True)
                log.info("Zweiter Start erkannt - zeige das Fenster")
                self.show()
        except OSError:
            pass

    # -- updates --------------------------------------------------------------------------------
    def check_update(self, quiet: bool) -> dict:
        try:
            release = updater.check(self.repo())
        except updater.UpdateError as error:
            if not quiet:
                log.info("Update-Prüfung: %s", error)
            return {"error": str(error)}
        self.app.update_release = release
        self.update["error"] = ""
        self.request_refresh()
        if release:
            log.info("Update verfügbar: %s", release.version)
            self.update_available(release, quiet)
            return {"version": release.version}
        return {}

    def install_update(self) -> dict:
        release = self.app.update_release
        if not release:
            return {"error": "Kein Update vorhanden."}
        if not updater.can_install():
            return {"error": "Updates installieren geht nur in der installierten Version."}
        if self.update["busy"]:
            return {}
        self.update.update(busy=True, progress=0.0, status="Lade Update …", error="")
        self.request_refresh()

        def progress(fraction):
            self.update["progress"] = fraction
            self.update["status"] = f"Lade Update … {int(fraction * 100)} %"
            self.request_refresh()
        try:
            path = updater.download(release, progress)
            self.update["status"] = "Installiere – BandControl startet gleich neu …"
            self.request_refresh()
            time.sleep(0.6)
            updater.launch_installer(path)
        except (updater.UpdateError, OSError) as error:
            self.update.update(busy=False, error=str(error), status="")
            self.request_refresh()
            return {"error": str(error)}
        threading.Thread(target=self.app.quit, daemon=True).start()
        return {"ok": True}

    def auto_check(self) -> None:
        """Check once a few seconds after start (if enabled)."""
        def run():
            time.sleep(6)
            if self.app.config["updates"].get("auto_check") and self.repo():
                self.check_update(quiet=True)
        threading.Thread(target=run, name="update-check", daemon=True).start()

