"""Small fallback dialogs (tkinter) and the tray icon (pystray)."""

from __future__ import annotations

import logging
import threading
from typing import Callable

log = logging.getLogger("bandcontrol.ui")


def message(title: str, text: str, ask: bool = False) -> bool:
    """A modal message box. Returns True for OK/Yes. Falls back to the console."""
    try:
        import tkinter
        from tkinter import messagebox
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            if ask:
                return bool(messagebox.askokcancel(title, text, parent=root))
            messagebox.showinfo(title, text, parent=root)
            return True
        finally:
            root.destroy()
    except Exception:
        print(f"\n== {title} ==\n{text}\n")
        if ask:
            return input("Weiter? [J/n] ").strip().lower() not in ("n", "nein", "no")
        return True


COLORS = {
    "offline": "#6b6c73",
    "connected": "#4fbf7f",
    "mouse": "#6d9eeb",
    "paused": "#e0a43a",
    "error": "#e05a52",
}


def app_state(app) -> str:
    c = app.controller
    return ("error" if app.error else "paused" if c.paused else "mouse" if c.cursor_on
            else "connected" if c.connected else "offline")


def _icon_image(state: str):
    from .gui.artwork import app_icon
    return app_icon(64, COLORS[state])


class Tray:
    """Tray icon with status, profiles and switches. Runs its own thread (`run_threaded`)."""

    def __init__(self, app):
        import pystray
        self.pystray = pystray
        self.app = app
        self.icon = pystray.Icon("BandControl", _icon_image("offline"), "BandControl", menu=self._menu())
        self._lock = threading.Lock()
        self._state = "offline"

    def _menu(self):
        p = self.pystray
        app = self.app

        def profile_item(name):
            label = app.config.profiles[name].get("label", name)
            return p.MenuItem(label, lambda icon, item: app.call(app.controller.set_profile, name),
                              checked=lambda item: app.controller.profile == name, radio=True)

        return p.Menu(
            p.MenuItem("BandControl öffnen", lambda icon, item: app.show_window(), default=True),
            p.MenuItem(lambda item: f"Update {app.update_release.version} installieren" if app.update_release else "Update",
                       lambda icon, item: app.install_update(), visible=lambda item: app.update_release is not None),
            p.MenuItem(lambda item: app.status_line()[:120], lambda icon, item: None, enabled=False),
            p.MenuItem(lambda item: "Letzte Aktion: " + (app.controller.last_action or "-")[:100],
                       lambda icon, item: None, enabled=False),
            p.Menu.SEPARATOR,
            p.MenuItem("Profil", p.Menu(lambda: [profile_item(n) for n in app.config.profiles])),
            p.MenuItem("Maus-Modus", lambda icon, item: app.call(app.controller.set_cursor, not app.controller.cursor_on),
                       checked=lambda item: app.controller.cursor_on),
            p.MenuItem("Pausieren", lambda icon, item: app.call(app.controller.set_paused, not app.controller.paused),
                       checked=lambda item: app.controller.paused),
            p.Menu.SEPARATOR,
            p.MenuItem("Belegung bearbeiten", lambda icon, item: app.show_window("bindings")),
            p.MenuItem("Mit Windows starten", lambda icon, item: app.toggle_autostart(),
                       checked=lambda item: app.autostart_enabled()),
            p.MenuItem("Protokoll öffnen", lambda icon, item: app.open_log()),
            p.Menu.SEPARATOR,
            p.MenuItem("Beenden", lambda icon, item: app.quit()),
        )

    def refresh(self) -> None:
        app = self.app
        state = app_state(app)
        with self._lock:
            try:
                if state != self._state:
                    self._state = state
                    self.icon.icon = _icon_image(state)
                self.icon.title = ("BandControl - " + app.status_line())[:127]
                self.icon.update_menu()
            except Exception:
                log.debug("Tray-Update fehlgeschlagen", exc_info=True)

    def notify(self, title: str, text: str) -> None:
        try:
            self.icon.notify(text, title)
        except Exception:
            log.debug("Benachrichtigung fehlgeschlagen", exc_info=True)

    def run(self, setup: Callable[[], None]) -> None:
        def on_ready(icon):
            icon.visible = True
            setup()
        self.icon.run(setup=on_ready)

    def run_threaded(self) -> None:
        try:
            self.run(lambda: None)
        except Exception:
            log.exception("Tray beendet")

    def stop(self) -> None:
        self.icon.stop()
