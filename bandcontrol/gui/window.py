"""The main window: sidebar navigation, page switching and thread-safe updates from the app."""

from __future__ import annotations

import copy
import logging
import queue
import sys
import threading

import customtkinter as ctk

from .. import __version__
from ..ui import app_state
from . import theme as t
from .artwork import app_icon, write_ico
from .page_bindings import BindingsPage
from .page_commands import CommandsPage
from .page_system import SettingsPage, UpdatesPage
from .pages import OverviewPage, SetupPage
from .widgets import ask, label

log = logging.getLogger("bandcontrol.gui")

NAV = [
    ("overview", "Übersicht", OverviewPage),
    ("setup", "Einrichtung", SetupPage),
    ("bindings", "Belegung", BindingsPage),
    ("commands", "Befehle", CommandsPage),
    ("settings", "Einstellungen", SettingsPage),
    ("updates", "Updates & Info", UpdatesPage),
]


class MainWindow(ctk.CTk):
    def __init__(self, app, start_hidden: bool = False):
        ctk.set_appearance_mode("dark")
        super().__init__(fg_color=t.BG)
        self.app = app
        self.has_tray = False
        self._queue: queue.Queue = queue.Queue()
        self._refresh = threading.Event()
        self._hint_shown = False
        self._closing = False
        self.title("BandControl")
        self.geometry("1140x760")
        self.minsize(1000, 660)
        self.icon_path = None
        try:
            path = app.directory / "icon.ico"
            if not path.exists():
                write_ico(path)
            self.icon_path = str(path)
            self.iconbitmap(self.icon_path)
        except Exception:
            log.debug("Fenster-Icon nicht gesetzt", exc_info=True)
        if sys.platform == "win32":
            try:  # own taskbar group and icon instead of python's
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BandControl.App")
            except Exception:
                pass

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.content = ctk.CTkFrame(self, fg_color=t.BG, corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew")
        self.pages: dict = {}
        self.current: str | None = None
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.show_page("overview" if app.identity is not None else "setup")
        if start_hidden:
            self.withdraw()
        self.after(60, self._poll)
        self.after(500, self._watch_show_flag)
        if app.config["updates"].get("auto_check") and updater_repo(app):
            self.after(8000, lambda: self._page("updates").check(quiet=True))

    # -- layout ------------------------------------------------------------------------------

    def _build_sidebar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color=t.SIDEBAR, corner_radius=0, width=236)
        bar.grid(row=0, column=0, sticky="nsw")
        bar.grid_propagate(False)
        bar.pack_propagate(False)
        brand = ctk.CTkFrame(bar, fg_color="transparent")
        brand.pack(fill="x", padx=20, pady=(24, 26))
        logo = app_icon(64)
        ctk.CTkLabel(brand, text="", image=ctk.CTkImage(logo, logo, (34, 34))).pack(side="left", padx=(0, 10))
        names = ctk.CTkFrame(brand, fg_color="transparent")
        names.pack(side="left")
        label(names, "BandControl", 17, weight="bold").pack(fill="x")
        label(names, "Neural Band für Windows", 11, t.TEXT_3).pack(fill="x")
        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        for key, text, _ in NAV:
            b = ctk.CTkButton(bar, text=text, anchor="w", height=40, corner_radius=10, fg_color="transparent",
                              hover_color=t.SURFACE_2, text_color=t.TEXT_2, font=t.font(14),
                              image=t.icon(key, 18, t.TEXT_2), compound="left",
                              command=lambda k=key: self.show_page(k))
            b.pack(fill="x", padx=12, pady=2)
            self.nav_buttons[key] = b
        self.update_badge = label(bar, "", 11, t.OK)

        footer = ctk.CTkFrame(bar, fg_color=t.SURFACE, corner_radius=12, border_width=1, border_color=t.BORDER)
        footer.pack(side="bottom", fill="x", padx=14, pady=16)
        row = ctk.CTkFrame(footer, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(12, 2))
        self.side_dot = ctk.CTkFrame(row, width=9, height=9, corner_radius=5, fg_color=t.OFF)
        self.side_dot.pack(side="left", padx=(0, 8))
        self.side_state = label(row, "", 13, weight="bold")
        self.side_state.pack(side="left")
        self.side_detail = label(footer, "", 11, t.TEXT_3, wraplength=180)
        self.side_detail.pack(fill="x", padx=14, pady=(0, 12))
        label(bar, f"Version {__version__}", 11, t.TEXT_3).pack(side="bottom", padx=26, anchor="w")

    def _page(self, key: str):
        if key not in self.pages:
            page_class = next(cls for k, _, cls in NAV if k == key)
            self.pages[key] = page_class(self)
        return self.pages[key]

    def show_page(self, key: str) -> None:
        if key == self.current:
            self.pages[key].on_show()
            return
        page = self._page(key)
        if self.current:
            leaving = self.pages[self.current]
            if hasattr(leaving, "_flush"):
                leaving._flush()
            leaving.pack_forget()
        self.current = key
        page.pack(fill="both", expand=True)
        for k, b in self.nav_buttons.items():
            active = k == key
            b.configure(fg_color=t.SURFACE_3 if active else "transparent", text_color=t.TEXT if active else t.TEXT_2,
                        image=t.icon(k, 18, t.TEXT if active else t.TEXT_2))
        page.on_show()

    # -- app → window (any thread) ----------------------------------------------------------------

    def post(self, function, *args) -> None:
        self._queue.put((function, args))

    def request_refresh(self) -> None:
        self._refresh.set()

    def _poll(self) -> None:
        if self._closing:
            return
        try:
            for _ in range(200):
                function, args = self._queue.get_nowait()
                try:
                    function(*args)
                except Exception:
                    log.exception("UI-Aufruf fehlgeschlagen")
        except queue.Empty:
            pass
        if self._refresh.is_set():
            self._refresh.clear()
            self.refresh()
        if not self._closing:
            self.after(60, self._poll)

    def refresh(self) -> None:
        state = app_state(self.app)
        self.side_dot.configure(fg_color=t.STATE_COLORS[state])
        title = t.STATE_LABELS[state]
        if state == "offline" and self.app.identity is None:
            title = "Nicht eingerichtet"
        self.side_state.configure(text=title)
        c = self.app.controller
        detail = self.app.error or c.status_text
        if c.connected:
            detail = c.profile_label + (f" · Akku {c.battery} %" if c.battery is not None else "")
        self.side_detail.configure(text=detail[:90])
        if self.current and self.winfo_viewable():
            try:
                self.pages[self.current].refresh()
            except Exception:
                log.exception("Seite konnte nicht aktualisiert werden")

    def gesture_seen(self, gesture: str) -> None:
        if self.current and self.winfo_viewable():
            self.pages[self.current].gesture_seen(gesture)

    def edit(self, mutate) -> None:
        data = copy.deepcopy(self.app.config.data)
        mutate(data)
        try:
            self.app.apply_config(data)
        except OSError as error:
            log.error("Einstellungen nicht gespeichert: %s", error)
        self.refresh()

    # -- window handling ------------------------------------------------------------------------

    def report_callback_exception(self, kind, value, trace) -> None:
        """Tk swallows errors in callbacks (no console with pythonw): put them in the log."""
        log.error("Fehler in der Oberfläche", exc_info=(kind, value, trace))

    def show(self, page: str | None = None) -> None:
        self.deiconify()
        if self.state() == "iconic":
            self.state("normal")
        self.lift()
        self.attributes("-topmost", True)
        self.after(300, lambda: self.attributes("-topmost", False))
        self.focus_force()
        if sys.platform == "win32":
            try:  # Windows only lets a background program take the foreground with explicit help
                import ctypes
                hwnd = int(self.wm_frame(), 16)
                ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                log.debug("SetForegroundWindow fehlgeschlagen", exc_info=True)
        if page:
            self.show_page(page)
        self.refresh()

    def on_close(self) -> None:
        if not self.has_tray:
            self.app.quit()
            return
        if self.current and hasattr(self.pages[self.current], "_flush"):
            self.pages[self.current]._flush()
        self.withdraw()
        if not self._hint_shown and self.app.tray:
            self._hint_shown = True
            self.app.tray.notify("BandControl läuft weiter", "Du findest BandControl im Infobereich unten rechts.")

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        for page in self.pages.values():
            if hasattr(page, "_flush"):
                try:
                    page._flush()
                except Exception:
                    pass
        self.quit()

    def _watch_show_flag(self) -> None:
        """A second start of BandControl leaves show.flag behind: bring this window to the front."""
        if self._closing:
            return
        flag = self.app.directory / "show.flag"
        try:
            if flag.exists():
                flag.unlink(missing_ok=True)
                log.info("Zweiter Start erkannt - zeige das Fenster")
                self.show()
        except Exception:
            log.exception("Fenster konnte nicht angezeigt werden")
        finally:
            self.after(500, self._watch_show_flag)

    def ask_repair(self) -> None:
        self.show("setup")
        if ask(self, "Band neu koppeln", "BandControl vergisst das Band und koppelt es neu. Danach:\n\n"
                                        "1. Band zurücksetzen: Knopf ca. 16 Sekunden halten.\n"
                                        "2. Knopf ca. 3 Sekunden halten, bis die LED blinkt.\n\n"
                                        "Falls nötig, wirst du vorher noch einmal bei Meta angemeldet.",
               ok="Neu koppeln", danger=True):
            self.app.reset_band()
            if self.app.meta_session is None:
                self._page("setup")._sign_in()
            self.refresh()

    def update_available(self, release, quiet: bool = False) -> None:
        button = self.nav_buttons["updates"]
        button.configure(text=f"Updates & Info  ·  {release.version}")
        if quiet and self.app.tray:
            self.app.tray.notify("Update verfügbar", f"BandControl {release.version} ist da – unter Updates "
                                                     "installieren.")


def updater_repo(app) -> str:
    from .. import updater
    return (app.config["updates"].get("repo") or updater.DEFAULT_REPO).strip()
