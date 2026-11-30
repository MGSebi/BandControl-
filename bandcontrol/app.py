"""BandControl: control a Windows PC with the Meta Neural Band.

Start: BandControl.exe / BandControl.pyw (window + tray) or BandControl-Debug.exe / debug.bat (with console).
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import logging
import logging.handlers
import os
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .actions import RecordingActions, WindowsActions, enable_dpi_awareness
from .config import Config, app_dir
from .firmware import use_bundled
from .controller import Controller
from .meta import MetaAuthError, MetaSession, MetaSessionInvalidError, PairClient, sign_in, write_callback
from .protocol import BandIdentityMismatchError, BandProtocolError
from .protocol.ceremony import FACTORY_RESET_HINT
from .storage import SecretStore
from .ui import message

log = logging.getLogger("bandcontrol")

PAIRING_HELP = (
    "So bringst du das Band in den Kopplungsmodus:\n\n"
    f"1. Zurücksetzen (empfohlen beim ersten Mal): {FACTORY_RESET_HINT}.\n"
    "2. Danach den Knopf ca. 3 Sekunden halten, bis die LED blinkt.\n\n"
    "Lass das Band in der Nähe des USB-Sticks. BandControl findet es automatisch, "
    "das Koppeln dauert ca. 10-30 Sekunden.")
MUTEX_NAME = "BandControlRunningMutex"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def setup_logging(verbose: bool) -> Path:
    path = app_dir() / "bandcontrol.log"
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(path, maxBytes=2_000_000, backupCount=2, encoding="utf-8")]
    if sys.stderr is not None and getattr(sys.stderr, "name", "") != os.devnull:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    for noisy in ("bumble", "urllib3", "PIL", "pywebview"):
        logging.getLogger(noisy).setLevel(logging.INFO if verbose else logging.WARNING)
    # Without a stick Bumble warns every 5 s; BandControl reports that itself (once).
    logging.getLogger("bumble.transport.usb").setLevel(logging.DEBUG if verbose else logging.ERROR)

    # Errors that would otherwise vanish (pythonw has no console).
    def log_exception(kind, value, trace):
        logging.getLogger("bandcontrol").error("Unbehandelter Fehler", exc_info=(kind, value, trace))
    sys.excepthook = log_exception
    threading.excepthook = lambda args: logging.getLogger("bandcontrol").error(
        "Unbehandelter Fehler im Thread %s", getattr(args.thread, "name", "?"),
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    return path


class App:
    def __init__(self, verbose: bool = False, actions=None):
        self.verbose = verbose
        self.directory = app_dir()
        self.log_path = self.directory / "bandcontrol.log"
        self.config = Config.load()
        self.store = SecretStore(self.directory)
        if actions is None:
            actions = WindowsActions() if WindowsActions else RecordingActions()
        self.controller = Controller(self.config, actions, notify=self._notify)
        self.controller.on_change = self._changed
        self.controller.on_gesture = self._gesture_seen
        self.tray = None
        self.gui = None
        self.error = ""
        self.usb_state = {"ok": None, "detail": "Noch nicht gesucht"}
        self.signing_in = False
        self._sign_in_cancel: threading.Event | None = None
        self.update_release = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self._stop = threading.Event()
        self._link = None
        self._restart = None  # asyncio.Event, set to drop the current link and start over
        self._task = None
        self.pair_client_factory = PairClient
        self.identity = self.store.load_identity()
        self.meta_session = MetaSession.from_dict(self.store.load("meta_session.bin"))

    # -- helpers for the UI thread -------------------------------------------------

    def call(self, function, *args) -> None:
        """Run a controller method on the Bluetooth thread."""
        if self.loop is not None:
            self.loop.call_soon_threadsafe(function, *args)

    def status_line(self) -> str:
        c = self.controller
        parts = [self.error or c.status_text]
        if c.connected:
            parts.append(f"Profil: {c.profile_label}" + (" + Maus" if c.cursor_on else ""))
            if c.battery is not None:
                parts.append(f"Akku {c.battery} %" + (" (lädt)" if c.charging else ""))
        return " · ".join(parts)

    def _changed(self) -> None:
        if self.tray:
            self.tray.refresh()
        if self.gui:
            self.gui.request_refresh()

    def _gesture_seen(self, gesture: str) -> None:
        if self.gui:
            self.gui.post(self.gui.gesture_seen, gesture)

    def _notify(self, title: str, text: str) -> None:
        if self.tray and self.config["notifications"]:
            self.tray.notify(title, text)

    def install_update(self) -> None:
        """From the tray: install the update that was found (web UI), or show the updates page."""
        if self.gui and hasattr(self.gui, "install_update"):
            self.gui.show("updates")
            self.gui.post(self.gui.install_update)
        else:
            self.show_window("updates")

    def show_window(self, page: str | None = None) -> None:
        if self.gui:
            self.gui.post(self.gui.show, page)

    def apply_config(self, data: dict) -> Config:
        """Save edited settings and use them right away (call from the UI thread)."""
        config = Config(self.config.path, copy.deepcopy(data))
        config.save()
        self.config = config
        if self.loop is not None and self.loop.is_running():
            self.call(self.controller.set_config, config)
        else:
            self.controller.set_config(config)
        self._changed()
        return config

    def band_info(self) -> dict:
        return self._band_state()

    def run_command(self, cid: str) -> bool:
        command = self.config.commands.get(cid)
        return bool(command) and self.controller.runner.run(cid, command)

    def set_status(self, text: str, error: bool = False) -> None:
        if error:
            if text != self.error:
                log.warning(text)
            self.error = text
        else:
            if text != self.controller.status_text:
                log.info(text)
            self.error = ""
        self.controller.set_status(text)

    def open_config(self) -> None:
        if hasattr(os, "startfile"):
            os.startfile(str(self.config.path))  # type: ignore[attr-defined]

    def open_log(self) -> None:
        if hasattr(os, "startfile"):
            os.startfile(str(self.log_path))  # type: ignore[attr-defined]

    def open_folder(self) -> None:
        if hasattr(os, "startfile"):
            os.startfile(str(self.directory))  # type: ignore[attr-defined]

    def reload_config(self) -> None:
        config = Config.load(self.config.path)
        self.config = config
        self.call(self.controller.set_config, config)
        problems = "\n".join(config.problems)
        self._notify("Einstellungen", "Neu geladen" + (f"\n{problems}" if problems else ""))
        self._changed()

    # -- autostart -------------------------------------------------------------

    def _startup_file(self) -> Path:
        # Used by version 0.1 (a .cmd in the Startup folder); replaced by the registry Run value.
        return Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup\BandControl.cmd"

    @staticmethod
    def launch_command(*args: str) -> str:
        if getattr(sys, "frozen", False):
            parts = [f'"{sys.executable}"']
        else:
            pythonw = Path(sys.executable).with_name("pythonw.exe")
            launcher = Path(__file__).resolve().parents[1] / "BandControl.pyw"
            parts = [f'"{pythonw if pythonw.exists() else sys.executable}"', f'"{launcher}"']
        return " ".join(parts + list(args))

    def autostart_enabled(self) -> bool:
        if sys.platform != "win32":
            return False
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, "BandControl")
            return True
        except OSError:
            return self._startup_file().exists()

    def set_autostart(self, enabled: bool) -> None:
        if sys.platform != "win32":
            return
        import winreg
        self._startup_file().unlink(missing_ok=True)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, "BandControl", 0, winreg.REG_SZ, self.launch_command("--minimized"))
            else:
                try:
                    winreg.DeleteValue(key, "BandControl")
                except OSError:
                    pass
        self._changed()

    def toggle_autostart(self) -> None:
        self.set_autostart(not self.autostart_enabled())

    # -- band pairing ----------------------------------------------------------

    def ensure_meta_session(self) -> bool:
        if self.meta_session is not None:
            return True
        if not message("BandControl - Meta-Anmeldung",
                       "Das Neural Band akzeptiert nur Geräte, die über ein Meta-Konto als Besitzer "
                       "eingetragen sind (dasselbe macht sonst die Meta AI App).\n\n"
                       "Gleich öffnet sich die Anmeldeseite von Meta (auth.meta.com) in deinem Browser. "
                       "Dein Passwort gibst du nur dort ein. BandControl bekommt nur ein Sitzungs-Token, "
                       "das verschlüsselt auf diesem PC gespeichert wird.\n\n"
                       "Fragt der Browser am Ende, ob er 'fb-viewapp' öffnen darf: 'Öffnen' wählen.",
                       ask=True):
            return False
        try:
            self.meta_session = sign_in()
        except (MetaAuthError, OSError) as error:
            message("BandControl", f"Die Anmeldung hat nicht geklappt:\n{error}")
            return False
        self.store.save("meta_session.bin", self.meta_session.to_dict())
        log.info("Meta-Anmeldung gespeichert")
        return True

    def start_sign_in(self, on_done) -> None:
        """Meta sign-in on a worker thread; `on_done(ok: bool, error: str)` runs on that thread."""
        if self.signing_in:
            return
        self.signing_in = True
        self._sign_in_cancel = threading.Event()
        cancel = self._sign_in_cancel

        def work():
            error = ""
            try:
                session = sign_in(cancel=cancel)
                self.meta_session = session
                self.store.save("meta_session.bin", session.to_dict())
                log.info("Meta-Anmeldung gespeichert")
                self.restart_link()
            except (MetaAuthError, OSError) as failure:
                error = str(failure)
                log.warning("Meta-Anmeldung: %s", error)
            except Exception as failure:  # noqa: BLE001 - shown to the user
                error = f"Unerwarteter Fehler: {failure}"
                log.exception("Meta-Anmeldung fehlgeschlagen")
            finally:
                self.signing_in = False
                self._changed()
            on_done(not error, error)
        threading.Thread(target=work, name="meta-login", daemon=True).start()
        self._changed()

    def cancel_sign_in(self) -> None:
        if self._sign_in_cancel:
            self._sign_in_cancel.set()

    def sign_out(self) -> None:
        self.meta_session = None
        self.store.delete("meta_session.bin")
        log.info("Meta-Anmeldung gelöscht")
        self._changed()

    def reset_band(self) -> None:
        """Forget the band (owner key, bond, address) and look for one in pairing mode."""
        self.identity = None
        self.store.delete("identity.bin")
        for name in ("band.json", "bluetooth_keys.json"):
            (self.directory / name).unlink(missing_ok=True)
        log.info("Band vergessen - warte auf ein Band im Kopplungsmodus")
        self.restart_link()
        self._changed()

    def restart_link(self) -> None:
        if self.loop and self._restart:
            self.loop.call_soon_threadsafe(self._restart.set)

    def first_run(self) -> bool:
        if self.identity is not None:
            return True
        if not self.ensure_meta_session():
            return False
        message("BandControl - Band koppeln", PAIRING_HELP)
        return True

    def _on_enrolled(self, identity, address: str) -> None:
        self.identity = identity
        self.store.save_identity(identity, self._link.band_name if self._link else "")
        self._save_band({"address": address, "name": self._link.band_name if self._link else ""})
        log.info("Band gekoppelt und Besitzer-Schlüssel gespeichert")
        self._notify("BandControl", "Band erfolgreich gekoppelt!")

    def _band_state(self) -> dict:
        try:
            return json.loads((self.directory / "band.json").read_text())
        except (OSError, ValueError):
            return {}

    def _save_band(self, value: dict) -> None:
        (self.directory / "band.json").write_text(json.dumps(value))

    def repair_band(self) -> None:
        """Forget the band and start the pairing again (from the tray)."""
        if self.gui:
            self.gui.post(self.gui.ask_repair)
            return
        threading.Thread(target=self._repair_band, daemon=True).start()

    def _repair_band(self) -> None:
        if not message("Band neu koppeln",
                       "BandControl vergisst das Band und koppelt es neu.\n\n" + PAIRING_HELP, ask=True):
            return
        self.identity = None
        self.store.delete("identity.bin")
        for name in ("band.json", "bluetooth_keys.json"):
            try:
                (self.directory / name).unlink()
            except FileNotFoundError:
                pass
        if self.meta_session is None and not self.ensure_meta_session():
            return
        self.restart_link()

    # -- Bluetooth thread --------------------------------------------------------

    def _usb_specs(self) -> list[str]:
        configured = self.config.data.get("usb")
        return [configured] if configured else [f"usb:{i}" for i in range(4)]

    async def _open_dongle(self):
        from .transport import open_usb_device
        errors = []
        for spec in self._usb_specs():
            try:
                device, transport = await asyncio.wait_for(open_usb_device(spec, self.directory), 20)
                log.info("Bluetooth-Stick geöffnet (%s)", spec)
                self.usb_state = {"ok": True, "detail": f"Bereit ({spec})"}
                return device, transport
            except Exception as error:  # noqa: BLE001 - show every reason in the log
                errors.append(f"{spec}: {error or error.__class__.__name__}")
        log.debug("USB-Sticks: %s", "; ".join(errors))
        firmware = [e for e in errors if "firmware" in e.lower()]
        self.usb_state = {"ok": False, "detail": ("Firmware fehlt: " + firmware[0]) if firmware else
                          "Kein Stick mit WinUSB-Treiber gefunden"}
        return None, None

    async def _frames(self) -> None:
        while not self._stop.is_set():
            try:
                self.controller.frame()
            except Exception:
                log.exception("Mauszeiger-Update fehlgeschlagen")
            await asyncio.sleep(0.008)

    async def _manager(self) -> None:
        from .transport import BandLink, LinkError
        self._restart = asyncio.Event()
        frames = asyncio.ensure_future(self._frames())
        device = transport = None
        failures = 0
        run = None
        try:
            while not self._stop.is_set():
                if device is None:
                    if self.usb_state["ok"] is not False:  # keep the error visible while retrying
                        self.set_status("Suche USB-Bluetooth-Stick ...")
                    device, transport = await self._open_dongle()
                    if device is None:
                        self.set_status("Kein USB-Bluetooth-Stick mit WinUSB-Treiber gefunden (siehe Anleitung)",
                                        error=True)
                        await asyncio.sleep(5)
                        continue
                if self.identity is None and self.meta_session is None:
                    self.set_status("Nicht gekoppelt - bitte in der Einrichtung mit Meta anmelden")
                    await self._wait_restart(30)
                    continue
                band = self._band_state()
                link = BandLink(device, self.controller.handle, self.set_status, self.identity,
                                meta_session=self.meta_session, band_address=band.get("address"),
                                on_enrolled=self._on_enrolled, pair_client_factory=self.pair_client_factory)
                self._link = link
                run = asyncio.ensure_future(link.run(scan_timeout=15))
                restart = asyncio.ensure_future(self._restart.wait())
                try:
                    done, _ = await asyncio.wait({run, restart}, return_when=asyncio.FIRST_COMPLETED)
                    if restart in done:
                        self._restart.clear()
                        await link.stop()
                        await asyncio.wait({run}, timeout=5)
                        run.cancel()
                        continue
                    run.result()
                    failures = 0
                except LinkError as error:
                    text = str(error)
                    if text == "Band nicht gefunden":
                        self.set_status("Warte auf das Band im Kopplungsmodus ..." if self.identity is None
                                        else "Band nicht in Reichweite - suche weiter ...")
                    else:
                        failures += 1
                        self.set_status(f"Verbindung verloren: {text}", error=True)
                except BandIdentityMismatchError as error:
                    failures += 1
                    self.set_status(f"{error} (Einrichtung: 'Band neu koppeln')", error=True)
                    if failures >= 3:
                        await self._wait_restart(None)
                        failures = 0
                        continue
                except MetaSessionInvalidError as error:
                    self.meta_session = None
                    self.store.delete("meta_session.bin")
                    self.set_status(f"{error} - bitte in der Einrichtung neu anmelden", error=True)
                    await self._wait_restart(None)
                    continue
                except (BandProtocolError, MetaAuthError) as error:
                    failures += 1
                    self.set_status(str(error), error=True)
                except asyncio.CancelledError:
                    raise
                except Exception as error:  # noqa: BLE001
                    failures += 1
                    log.exception("Unerwarteter Fehler")
                    self.set_status(f"Fehler: {error}", error=True)
                    if "USB" in str(error) or "transport" in str(error).lower():
                        device = None
                        self.usb_state = {"ok": False, "detail": "Stick getrennt"}
                finally:
                    restart.cancel()
                    if run.done():
                        self._link = None
                    self.controller.set_connected(False)
                await asyncio.sleep(min(10, 1 + failures * 2))
        finally:
            frames.cancel()
            link = self._link
            if link is not None:
                await link.stop()
            if run is not None and not run.done():
                await asyncio.wait({run}, timeout=5)
                run.cancel()
                await asyncio.gather(run, return_exceptions=True)
            if transport is not None:
                await transport.close()

    async def _wait_restart(self, timeout: float | None) -> None:
        try:
            await asyncio.wait_for(self._restart.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        self._restart.clear()

    def _bluetooth_thread(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self._task = self.loop.create_task(self._manager())
            self.loop.run_until_complete(self._task)
        except asyncio.CancelledError:
            pass
        finally:
            self.loop.close()

    # -- main ----------------------------------------------------------------------

    def quit(self) -> None:
        self._stop.set()
        self.cancel_sign_in()
        if self.loop and self._task:
            try:
                self.loop.call_soon_threadsafe(self._task.cancel)
            except RuntimeError:  # loop already closed
                pass
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        if self.gui:
            self.gui.post(self.gui.close)

    def run(self, minimized: bool = False) -> None:
        log.info("BandControl %s startet", __version__)
        use_bundled()
        enable_dpi_awareness()
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.winmm.timeBeginPeriod(1)  # smooth pointer timing
        MainWindow = None
        try:
            from .webview_app import WebWindow, available
            if available():
                MainWindow = WebWindow
            else:
                log.warning("WebView2 fehlt - nutze die einfache Oberfläche")
        except Exception:
            log.exception("Web-Oberfläche nicht verfügbar")
        if MainWindow is None:
            try:
                from .gui.window import MainWindow
            except Exception:
                log.exception("Oberfläche nicht verfügbar - nur Tray")
        if MainWindow is not None:
            self._run_gui(MainWindow, minimized or bool(self.config["start_minimized"]))
            return
        if not self.first_run():
            return
        thread = threading.Thread(target=self._bluetooth_thread, name="bluetooth", daemon=True)
        try:
            from .ui import Tray
            self.tray = Tray(self)
        except Exception:
            log.warning("Kein Tray-Symbol verfügbar (pystray/Pillow fehlt) - nur Konsole")
            self.tray = None
        if self.tray:
            self.tray.run(setup=thread.start)
        else:
            thread.start()
            try:
                while thread.is_alive():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
        self.quit()
        thread.join(timeout=6)

    def _run_gui(self, window_class, minimized: bool) -> None:
        bluetooth = threading.Thread(target=self._bluetooth_thread, name="bluetooth", daemon=True)
        self.gui = window_class(self, start_hidden=minimized)
        try:
            from .ui import Tray
            self.tray = Tray(self)
            threading.Thread(target=self.tray.run_threaded, name="tray", daemon=True).start()
        except Exception:
            log.warning("Kein Tray-Symbol verfügbar - das Fenster bleibt offen", exc_info=True)
            self.tray = None
            self.gui.show()
        self.gui.has_tray = self.tray is not None
        bluetooth.start()
        if hasattr(self.gui, "auto_check"):
            self.gui.auto_check()
        try:
            self.gui.mainloop()
        finally:
            self.gui = None
            self.quit()
            bluetooth.join(timeout=6)


def single_instance(directory: Path) -> bool:
    """True if this is the only running BandControl. Otherwise ask the running one to show its window."""
    if sys.platform != "win32":
        return True
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if handle and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        try:  # we are the program the user just started: let the running one take the foreground
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
        except Exception:
            pass
        (directory / "show.flag").write_text("1")
        return False
    single_instance.handle = handle  # keep it open for the process lifetime
    return True


def is_debug_exe() -> bool:
    """BandControl-Debug.exe: the installed program with a console and a detailed log."""
    return bool(getattr(sys, "frozen", False)) and Path(sys.executable).stem.lower().endswith("-debug")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="BandControl", description="Meta Neural Band als PC-Steuerung")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "callback", "login", "forget", "usb", "firmware"])
    parser.add_argument("url", nargs="?")
    parser.add_argument("-v", "--verbose", action="store_true", help="ausführliches Protokoll")
    parser.add_argument("--minimized", action="store_true", help="nur im Tray starten")
    args = parser.parse_args(argv)
    if args.command == "callback":
        write_callback(args.url or "")
        return
    debug = is_debug_exe()
    setup_logging(args.verbose or debug)
    if args.command == "login":
        from .login_window import run as login_window
        sys.exit(login_window(args.url or ""))
    try:
        _run_command(args)
    finally:
        if debug and args.command != "run" and sys.stdin is not None:
            try:
                input("\nEnter drücken zum Schließen ...")
            except (EOFError, OSError):
                pass


def _run_command(args) -> None:
    if args.command == "forget":
        SecretStore().forget_band()
        for name in ("band.json",):
            (app_dir() / name).unlink(missing_ok=True)
        print("Band, Meta-Anmeldung und Bluetooth-Kopplung wurden vergessen.")
        return
    if args.command == "firmware":
        from .firmware import download_all
        download_all(directory=Path(args.url) if args.url else None)
        return
    if args.command == "usb":
        from bumble.apps import usb_probe
        sys.argv = ["usb_probe", "--verbose"]
        try:
            usb_probe.main()
        except SystemExit:
            pass
        return
    if not single_instance(app_dir()):
        log.info("BandControl läuft bereits - bringe das Fenster nach vorne")
        return
    App(verbose=args.verbose or is_debug_exe()).run(minimized=args.minimized)
