"""Settings page and the updates & about page."""

from __future__ import annotations

import copy
import threading
import webbrowser

import customtkinter as ctk

from .. import __version__, updater
from ..config import DEFAULTS
from . import theme as t
from .artwork import app_icon
from .pages import Page, section
from .widgets import ask, button, card, entry, info, label, option_menu, segmented, slider, switch


def set_entry(field, value: str) -> None:
    """Show a saved value without fighting the user's typing or wiping the placeholder."""
    try:
        if field.focus_get() is field._entry:
            return
    except KeyError:  # focus is in a closed dialog
        pass
    if field.get() != value:
        field.delete(0, "end")
        if value:
            field.insert(0, value)
        else:
            field._activate_placeholder()


class SettingsPage(Page):
    title = "Einstellungen"
    subtitle = "Mauszeiger, Drehregler, Start und Daten."

    HANDS = {"auto": "Automatisch", "left": "Links", "right": "Rechts"}

    def __init__(self, window):
        super().__init__(window)
        self._jobs: dict[str, str] = {}
        self._loading = False
        self._sliders = []

        s = section(self.body, "Hand", "An welchem Handgelenk trägst du das Band? „Automatisch“ übernimmt die "
                                       "Einstellung vom Band.")
        self.hand = segmented(s, list(self.HANDS.values()), command=self._hand)
        self.hand.pack(anchor="w", pady=(10, 0))

        s = section(self.body, "Mauszeiger", "Im Maus-Modus bewegt dein Unterarm den Zeiger.")
        self._slider(s, "Tempo", 15, 120, 105, ("cursor", "speed"), lambda v: f"{v:.0f}", integer=True)
        self._slider(s, "Ruhe (0 = direkt, 1 = sehr ruhig)", 0, 1, 20, ("cursor", "steadiness"),
                     lambda v: f"{v:.2f}")
        self._slider(s, "Beschleunigung schneller Bewegungen", 1, 3, 20, ("cursor", "flick_boost"),
                     lambda v: f"{v:.1f}×")
        self._slider(s, "Scroll-Schritte pro Wisch", 1, 10, 9, ("cursor", "scroll_notches"), lambda v: f"{v:.0f}",
                     integer=True)

        s = section(self.body, "Pinch + Drehen", "Zeigefinger halten und Handgelenk drehen (z. B. für die "
                                                 "Lautstärke). Was es tut, stellst du pro Profil unter "
                                                 "„Belegung“ ein.")
        self._slider(s, "Empfindlichkeit", 0.5, 4, 35, ("dial", "sensitivity"), lambda v: f"{v:.1f}×")
        self.invert = switch(s, "Drehrichtung umkehren",
                             command=lambda: self._set(("dial", "invert"), bool(self.invert.get())))
        self.invert.pack(anchor="w", pady=(14, 0))

        s = section(self.body, "Start & Hinweise")
        self.autostart = switch(s, "Mit Windows starten", command=self._autostart)
        self.autostart.pack(anchor="w", pady=(10, 0))
        self.minimized = switch(s, "Beim Start nur im Infobereich (Tray) zeigen",
                                command=lambda: self._set(("start_minimized",), bool(self.minimized.get())))
        self.minimized.pack(anchor="w", pady=(10, 0))
        self.notify = switch(s, "Windows-Hinweise bei Profil- und Moduswechsel",
                             command=lambda: self._set(("notifications",), bool(self.notify.get())))
        self.notify.pack(anchor="w", pady=(10, 0))
        row = ctk.CTkFrame(s, fg_color="transparent")
        row.pack(fill="x", pady=(16, 0))
        label(row, "Startprofil", 13).pack(side="left")
        self.start = option_menu(row, ["–"], command=self._start_profile, width=220)
        self.start.pack(side="right")

        s = section(self.body, "Bluetooth-Stick", "Normalerweise automatisch. Falls BandControl den falschen Stick "
                                                  "nimmt, trag die USB-ID ein, z. B. 2357:0604 (TP-Link UB500). "
                                                  "Gilt nach einem Neustart von BandControl.")
        row = ctk.CTkFrame(s, fg_color="transparent")
        row.pack(fill="x", pady=(10, 0))
        self.usb = entry(row, "automatisch", width=260)
        self.usb.pack(side="left")
        button(row, "Übernehmen", self._usb).pack(side="left", padx=(8, 0))

        s = section(self.body, "Daten & Fehlersuche",
                    f"Einstellungen, Kopplung und Protokoll liegen in {self.app.directory}.")
        row = ctk.CTkFrame(s, fg_color="transparent")
        row.pack(fill="x", pady=(10, 0))
        button(row, "Protokoll öffnen", self.app.open_log, icon="info").pack(side="left", padx=(0, 8))
        button(row, "Datenordner öffnen", self.app.open_folder, icon="folder").pack(side="left", padx=(0, 8))
        button(row, "Zurücksetzen", self._reset, kind="danger").pack(side="right")

    def _slider(self, master, title: str, low, high, steps, path, fmt, integer: bool = False):
        row = ctk.CTkFrame(master, fg_color="transparent")
        row.pack(fill="x", pady=(14, 0))
        label(row, title, 13).pack(side="left")
        value_label = label(row, "", 13, t.TEXT_2, width=60, anchor="e")
        value_label.pack(side="right")
        widget = slider(master, low, high, steps=steps)
        widget.pack(fill="x", pady=(6, 0))

        def changed(value):
            value_label.configure(text=fmt(value))
            if not self._loading:
                self._debounced(path, round(value) if integer else round(float(value), 3))
        widget.configure(command=changed)
        self._sliders.append((widget, value_label, fmt, path))

    def _debounced(self, path, value) -> None:
        key = ".".join(path)
        if key in self._jobs:
            self.after_cancel(self._jobs[key])

        def fire():
            self._jobs.pop(key, None)
            self._set(path, value)
        self._jobs[key] = self.after(350, fire)

    def _set(self, path, value) -> None:
        if self._loading:
            return

        def mutate(data):
            target = data
            for part in path[:-1]:
                target = target[part]
            target[path[-1]] = value
        self.edit(mutate)

    def _hand(self, text: str) -> None:
        self._set(("hand",), next(k for k, v in self.HANDS.items() if v == text))

    def _autostart(self) -> None:
        try:
            self.app.set_autostart(bool(self.autostart.get()))
        except OSError as error:
            info(self, "Autostart", f"Konnte den Autostart nicht ändern: {error}")

    def _start_profile(self, text: str) -> None:
        for pid, profile in self.data["profiles"].items():
            if profile.get("label", pid) == text:
                self._set(("start_profile",), pid)

    def _usb(self) -> None:
        value = self.usb.get().strip()

        def mutate(data):
            if value:
                data["usb"] = value if value.startswith("usb:") else f"usb:{value}"
            else:
                data.pop("usb", None)
        self.edit(mutate)
        info(self, "Bluetooth-Stick", "Gespeichert. Die Änderung gilt nach einem Neustart von BandControl.")

    def _reset(self) -> None:
        if not ask(self, "Einstellungen zurücksetzen",
                   "Alle Belegungen, Profile und Zeiger-Einstellungen auf den Auslieferungszustand setzen? Deine "
                   "eigenen Befehle und die Kopplung mit dem Band bleiben erhalten.", ok="Zurücksetzen",
                   danger=True):
            return
        fresh = copy.deepcopy(DEFAULTS)
        fresh["commands"] = copy.deepcopy(self.data["commands"])
        fresh["updates"] = copy.deepcopy(self.data["updates"])

        def mutate(data):
            data.clear()
            data.update(fresh)
        self.edit(mutate)

    def refresh(self) -> None:
        self._loading = True
        try:
            data = self.data
            self.hand.set(self.HANDS.get(data["hand"], "Automatisch"))
            for widget, value_label, fmt, path in self._sliders:
                if ".".join(path) in self._jobs:
                    continue
                value = float(data[path[0]][path[1]])
                widget.set(value)
                value_label.configure(text=fmt(value))
            (self.invert.select if data["dial"].get("invert") else self.invert.deselect)()
            (self.autostart.select if self.app.autostart_enabled() else self.autostart.deselect)()
            (self.minimized.select if data.get("start_minimized") else self.minimized.deselect)()
            (self.notify.select if data.get("notifications") else self.notify.deselect)()
            self.start.configure(values=[p.get("label", pid) for pid, p in data["profiles"].items()])
            self.start.set(data["profiles"][data["start_profile"]].get("label", data["start_profile"]))
            set_entry(self.usb, data.get("usb", ""))
        finally:
            self._loading = False


class UpdatesPage(Page):
    title = "Updates & Info"
    subtitle = "BandControl aktuell halten."

    def __init__(self, window):
        super().__init__(window)
        self._busy = False
        box = card(self.body)
        box.pack(fill="x", padx=14, pady=(0, 14))
        inner = ctk.CTkFrame(box, fg_color="transparent")
        inner.pack(fill="x", padx=22, pady=20)
        logo = app_icon(64)
        ctk.CTkLabel(inner, text="", image=ctk.CTkImage(logo, logo, (56, 56))).pack(side="left", padx=(0, 16))
        texts = ctk.CTkFrame(inner, fg_color="transparent")
        texts.pack(side="left", fill="x", expand=True)
        label(texts, "BandControl", 18, weight="bold").pack(fill="x")
        label(texts, f"Version {__version__}", 13, t.TEXT_2).pack(fill="x")
        self.status = label(texts, "", 13, t.TEXT_2, wraplength=460)
        self.status.pack(fill="x", pady=(6, 0))
        self.check_button = button(inner, "Nach Updates suchen", self.check, icon="updates")
        self.check_button.pack(side="right")
        self.top_card = box

        self.release_card = card(self.body)
        ri = ctk.CTkFrame(self.release_card, fg_color="transparent")
        ri.pack(fill="x", padx=22, pady=18)
        self.release_title = label(ri, "", 15, weight="bold")
        self.release_title.pack(fill="x")
        self.notes = ctk.CTkTextbox(ri, height=150, fg_color=t.SURFACE_2, text_color=t.TEXT_2, font=t.font(12),
                                    corner_radius=10, border_width=0, wrap="word")
        self.notes.pack(fill="x", pady=(10, 10))
        self.progress = ctk.CTkProgressBar(ri, height=6, fg_color=t.SURFACE_3, progress_color="#c9c9cf")
        self.progress.set(0)
        self.release_buttons = ctk.CTkFrame(ri, fg_color="transparent")
        self.release_buttons.pack(fill="x")
        self.install_button = button(self.release_buttons, "Herunterladen und installieren", self.install,
                                     kind="primary", icon="updates")
        self.install_button.pack(side="left")
        button(self.release_buttons, "Release-Seite", self._open_release, kind="ghost",
               icon="link").pack(side="left", padx=(8, 0))

        s = section(self.body, "Update-Einstellungen",
                    "Updates kommen als GitHub-Release mit einer Setup-Datei. Die Installation läuft still im "
                    "Hintergrund; deine Einstellungen, Befehle und die Kopplung bleiben erhalten.")
        self.auto = switch(s, "Beim Start automatisch nach Updates suchen", command=self._auto)
        self.auto.pack(anchor="w", pady=(10, 0))
        row = ctk.CTkFrame(s, fg_color="transparent")
        row.pack(fill="x", pady=(14, 0))
        label(row, "GitHub-Repository", 13).pack(side="left")
        self.repo = entry(row, "besitzer/BandControl", width=260)
        self.repo.pack(side="right")
        self.repo.bind("<FocusOut>", lambda event: self._repo())
        self.repo.bind("<Return>", lambda event: self._repo())

        s = section(self.body, "Über BandControl",
                    "Steuert Windows mit dem Meta Neural Band. Inoffiziell – nicht von Meta unterstützt.\n\n"
                    "Das Band-Protokoll stammt aus dem Open-Source-Projekt Kinesis (MIT-Lizenz), der Bluetooth-Stack "
                    "ist Bumble von Google (Apache 2.0), die Oberfläche nutzt CustomTkinter (MIT). Die Realtek-"
                    "Firmware stammt aus linux-firmware. Die Band-Grafik ist eine eigene Illustration.")
        row = ctk.CTkFrame(s, fg_color="transparent")
        row.pack(fill="x", pady=(12, 0))
        button(row, "Kinesis", lambda: webbrowser.open("https://github.com/callbacked/kinesis"), kind="ghost",
               icon="link").pack(side="left")
        button(row, "Bumble", lambda: webbrowser.open("https://github.com/google/bumble"), kind="ghost",
               icon="link").pack(side="left")
        button(row, "Protokoll öffnen", self.app.open_log, kind="ghost", icon="info").pack(side="left")

    def refresh(self) -> None:
        data = self.data["updates"]
        (self.auto.select if data.get("auto_check") else self.auto.deselect)()
        set_entry(self.repo, data.get("repo", ""))
        release = self.app.update_release
        if release:
            if not self.release_card.winfo_ismapped():
                self.release_card.pack(fill="x", padx=14, pady=(0, 14), after=self.top_card)
            self.release_title.configure(text=f"Version {release.version} ist verfügbar")
            self.notes.configure(state="normal")
            self.notes.delete("1.0", "end")
            self.notes.insert("1.0", release.notes.strip() or "Keine Beschreibung.")
            self.notes.configure(state="disabled")
            self.install_button.configure(state="normal" if updater.can_install() and not self._busy else "disabled")
        else:
            self.release_card.pack_forget()
        if not self._busy and not self.status.cget("text") and not updater.can_install():
            self.status.configure(text="Diese Version läuft aus dem Quellcode – Updates bitte über git bzw. "
                                       "eine neue Setup-Datei.")

    def repo_name(self) -> str:
        return (self.data["updates"].get("repo") or updater.DEFAULT_REPO).strip()

    def check(self, quiet: bool = False) -> None:
        if self._busy:
            return
        self._busy = True
        self.check_button.configure(state="disabled")
        self.status.configure(text="Suche nach Updates …", text_color=t.TEXT_2)
        repo = self.repo_name()

        def work():
            try:
                release, error = updater.check(repo), ""
            except updater.UpdateError as failure:
                release, error = None, str(failure)
            self.window.post(self._checked, release, error, quiet)
        threading.Thread(target=work, name="update-check", daemon=True).start()

    def _checked(self, release, error: str, quiet: bool) -> None:
        self._busy = False
        self.check_button.configure(state="normal")
        self.app.update_release = release
        if error:
            self.status.configure(text=error, text_color=t.WARN)
        elif release:
            self.status.configure(text=f"Neue Version {release.version} verfügbar.", text_color=t.OK)
            self.window.update_available(release, quiet)
        else:
            self.status.configure(text="Du hast die neueste Version.", text_color=t.TEXT_2)
        self.refresh()

    def install(self) -> None:
        release = self.app.update_release
        if not release or self._busy:
            return
        if not ask(self, "Update installieren", f"Version {release.version} herunterladen und installieren? "
                                                 "BandControl wird dafür kurz beendet und startet danach neu.",
                   ok="Installieren"):
            return
        self._busy = True
        self.install_button.configure(state="disabled")
        self.progress.pack(fill="x", pady=(0, 10), before=self.release_buttons)
        self.progress.set(0)
        self.status.configure(text="Lade Update …", text_color=t.TEXT_2)

        def work():
            try:
                path = updater.download(release, lambda f: self.window.post(self.progress.set, f))
                self.window.post(self._downloaded, path, "")
            except updater.UpdateError as failure:
                self.window.post(self._downloaded, None, str(failure))
        threading.Thread(target=work, name="update-download", daemon=True).start()

    def _downloaded(self, path, error: str) -> None:
        if error:
            self._busy = False
            self.progress.pack_forget()
            self.status.configure(text=error, text_color=t.ERR)
            self.refresh()
            return
        self.status.configure(text="Starte Installation …", text_color=t.TEXT_2)
        try:
            updater.launch_installer(path)
        except (updater.UpdateError, OSError) as failure:
            self._busy = False
            self.status.configure(text=f"Installation nicht gestartet: {failure}", text_color=t.ERR)
            return
        self.app.quit()

    def _open_release(self) -> None:
        if self.app.update_release:
            webbrowser.open(self.app.update_release.page)

    def _auto(self) -> None:
        value = bool(self.auto.get())
        self.edit(lambda data: data["updates"].__setitem__("auto_check", value))

    def _repo(self) -> None:
        value = self.repo.get().strip().removeprefix("https://github.com/").strip("/")
        if value != self.data["updates"].get("repo", ""):
            self.edit(lambda data: data["updates"].__setitem__("repo", value))
