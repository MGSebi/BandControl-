"""The pages of the main window: overview, setup, bindings, commands, settings, updates."""

from __future__ import annotations

import logging
import webbrowser

import customtkinter as ctk

from ..config import GESTURES, MOUSE_GESTURES, effective_binding
from ..ui import app_state
from . import theme as t
from .artwork import band_image, gesture_glyph
from .widgets import action_text, ask, button, card, chip, dot, info, label, scroll_area, segmented, switch

log = logging.getLogger("bandcontrol.gui")

ZADIG_URL = "https://zadig.akeo.ie/"
ZADIG_HELP = (
    "1. Den USB-Bluetooth-Stick einstecken (z. B. TP-Link UB500 oder ASUS USB-BT500).\n"
    "2. Zadig herunterladen und starten.\n"
    "3. Im Menü Options → List All Devices aktivieren.\n"
    "4. Den Stick auswählen. Beim TP-Link UB500 steht dort die USB ID 2357 0604. "
    "Nicht das eingebaute Bluetooth des PCs wählen! Im Zweifel den Stick ab- und anstecken "
    "und schauen, welcher Eintrag verschwindet.\n"
    "5. Als Treiber WinUSB wählen und auf Replace Driver klicken.\n\n"
    "BandControl findet den Stick danach innerhalb weniger Sekunden von selbst.\n\n"
    "Rückgängig: Geräte-Manager → Stick → Gerät deinstallieren → Treiber entfernen → neu einstecken.")
META_HELP = (
    "Das Neural Band akzeptiert nur Geräte, die über ein Meta-Konto als Besitzer eingetragen sind "
    "(dasselbe macht sonst die Meta AI App).\n\n"
    "Gleich öffnet sich ein Anmeldefenster mit der echten Meta-Seite (auth.meta.com). Melde dich dort an – "
    "auch wenn du im Browser schon angemeldet bist, fragt Meta hier noch einmal nach. Dein Passwort geht nur an "
    "Meta. BandControl bekommt nur ein Sitzungs-Token, das verschlüsselt auf diesem PC gespeichert wird.\n\n"
    "Nach dem Bestätigen schließt sich das Fenster von selbst.")
PAIR_HELP = (
    "1. Band zurücksetzen (beim ersten Mal empfohlen): Knopf ca. 16 Sekunden halten.\n"
    "2. Danach den Knopf ca. 3 Sekunden halten, bis die LED blinkt.\n"
    "3. Band in die Nähe des USB-Sticks legen. Das Koppeln dauert ca. 10–30 Sekunden.")


class Page(ctk.CTkFrame):
    title = ""
    subtitle = ""

    def __init__(self, window):
        super().__init__(window.content, fg_color="transparent", corner_radius=0)
        self.window = window
        self.app = window.app
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=36, pady=(30, 4))
        self.header = header
        label(header, self.title, 26, weight="bold").pack(side="left")
        self.subtitle_label = label(self, self.subtitle, 13, t.TEXT_2)
        self.subtitle_label.pack(fill="x", padx=36, pady=(0, 14))
        self.body = scroll_area(self)
        self.body.pack(fill="both", expand=True, padx=(22, 6), pady=(0, 10))

    @property
    def data(self) -> dict:
        return self.app.config.data

    def edit(self, mutate) -> None:
        self.window.edit(mutate)

    def refresh(self) -> None:
        pass

    def on_show(self) -> None:
        self.refresh()

    def gesture_seen(self, gesture: str) -> None:
        pass


def section(master, title: str, text: str = "") -> ctk.CTkFrame:
    box = card(master)
    box.pack(fill="x", padx=14, pady=(0, 14))
    inner = ctk.CTkFrame(box, fg_color="transparent")
    inner.pack(fill="x", padx=22, pady=18)
    label(inner, title, 15, weight="bold").pack(fill="x")
    if text:
        label(inner, text, 12, t.TEXT_2, wraplength=680).pack(fill="x", pady=(2, 0))
    return inner


# -- overview ---------------------------------------------------------------------------------

class OverviewPage(Page):
    title = "Übersicht"
    subtitle = "Status deines Neural Bands und die aktuelle Belegung."

    def __init__(self, window):
        super().__init__(window)
        self._images: dict[str, ctk.CTkImage] = {}
        self._summary_key = None
        self._profiles_key = None

        self.banner = card(self.body, fg_color="#202024")
        inner = ctk.CTkFrame(self.banner, fg_color="transparent")
        inner.pack(fill="x", padx=22, pady=16)
        text = ctk.CTkFrame(inner, fg_color="transparent")
        text.pack(side="left", fill="x", expand=True)
        label(text, "Noch nicht eingerichtet", 15, weight="bold").pack(fill="x")
        label(text, "In drei Schritten zum ersten Wisch: USB-Stick vorbereiten, mit Meta anmelden, Band koppeln.",
              12, t.TEXT_2).pack(fill="x")
        button(inner, "Einrichtung starten", lambda: window.show_page("setup"), kind="primary").pack(side="right")

        hero = card(self.body)
        hero.pack(fill="x", padx=14, pady=(0, 14))
        self.hero = hero
        hero.grid_columnconfigure(1, weight=1)
        self.band = ctk.CTkLabel(hero, text="")
        self.band.grid(row=0, column=0, padx=(18, 6), pady=10)
        right = ctk.CTkFrame(hero, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 26), pady=26)
        status_row = ctk.CTkFrame(right, fg_color="transparent")
        status_row.pack(fill="x")
        self.state_dot = dot(status_row, t.OFF, 12)
        self.state_dot.pack(side="left", padx=(0, 10))
        self.state_label = label(status_row, "", 26, weight="bold")
        self.state_label.pack(side="left")
        self.detail = label(right, "", 13, t.TEXT_2, wraplength=430)
        self.detail.pack(fill="x", pady=(6, 12))
        chips = ctk.CTkFrame(right, fg_color="transparent")
        chips.pack(fill="x")
        self.battery_chip = chip(chips, "Akku –")
        self.battery_chip.pack(side="left", padx=(0, 6))
        self.hand_chip = chip(chips, "Hand –")
        self.hand_chip.pack(side="left", padx=(0, 6))
        self.band_chip = chip(chips, "")
        self.band_chip.pack(side="left")
        label(right, "PROFIL", 11, t.TEXT_3, weight="bold").pack(fill="x", pady=(22, 6))
        self.profiles = segmented(right, ["–"], command=self._pick_profile)
        self.profiles.pack(anchor="w")
        switches = ctk.CTkFrame(right, fg_color="transparent")
        switches.pack(fill="x", pady=(20, 0))
        self.mouse_switch = switch(switches, "Maus-Modus", command=self._toggle_mouse)
        self.mouse_switch.pack(side="left", padx=(0, 24))
        self.pause_switch = switch(switches, "Pausieren", command=self._toggle_pause)
        self.pause_switch.pack(side="left")

        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(0, 14))
        row.grid_columnconfigure((0, 1), weight=1, uniform="a")
        gesture_card = card(row)
        gesture_card.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        gi = ctk.CTkFrame(gesture_card, fg_color="transparent")
        gi.pack(fill="x", padx=20, pady=16)
        label(gi, "LETZTE GESTE", 11, t.TEXT_3, weight="bold").pack(fill="x")
        line = ctk.CTkFrame(gi, fg_color="transparent")
        line.pack(fill="x", pady=(8, 0))
        self.gesture_icon = ctk.CTkLabel(line, text="", width=36)
        self.gesture_icon.pack(side="left", padx=(0, 10))
        self.gesture_label = label(line, "Noch keine", 15)
        self.gesture_label.pack(side="left")
        action_card = card(row)
        action_card.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        ai = ctk.CTkFrame(action_card, fg_color="transparent")
        ai.pack(fill="x", padx=20, pady=16)
        label(ai, "LETZTE AKTION", 11, t.TEXT_3, weight="bold").pack(fill="x")
        self.action_label = label(ai, "Noch keine", 15, wraplength=330)
        self.action_label.pack(fill="x", pady=(14, 4))

        self.summary = card(self.body)
        self.summary.pack(fill="x", padx=14, pady=(0, 14))
        head = ctk.CTkFrame(self.summary, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(18, 6))
        self.summary_title = label(head, "Belegung", 15, weight="bold")
        self.summary_title.pack(side="left")
        button(head, "Bearbeiten", lambda: window.show_page("bindings"), icon="edit").pack(side="right")
        self.summary_rows = ctk.CTkFrame(self.summary, fg_color="transparent")
        self.summary_rows.pack(fill="x", padx=22, pady=(0, 16))
        self._gesture_job = None

    def _band(self, color: str) -> ctk.CTkImage:
        if color not in self._images:
            image = band_image(300, color)
            self._images[color] = ctk.CTkImage(light_image=image, dark_image=image, size=(300, 300))
        return self._images[color]

    def _pick_profile(self, value: str) -> None:
        for pid, profile in self.data["profiles"].items():
            if profile.get("label", pid) == value:
                self.app.call(self.app.controller.set_profile, pid)

    def _toggle_mouse(self) -> None:
        c = self.app.controller
        if not c.connected:
            self.mouse_switch.deselect()
            return
        self.app.call(c.set_cursor, bool(self.mouse_switch.get()))

    def _toggle_pause(self) -> None:
        self.app.call(self.app.controller.set_paused, bool(self.pause_switch.get()))

    def refresh(self) -> None:
        app, c = self.app, self.app.controller
        state = app_state(app)
        color = t.STATE_COLORS[state]
        self.band.configure(image=self._band(color))
        self.state_dot.configure(fg_color=color)
        title = t.STATE_LABELS[state]
        if state == "offline" and app.identity is None:
            title = "Nicht eingerichtet"
        self.state_label.configure(text=title)
        self.detail.configure(text=app.error or c.status_text)
        if c.battery is not None:
            self.battery_chip.configure(text=f"Akku {c.battery} %" + (" · lädt" if c.charging else ""),
                                        text_color=t.WARN if c.battery < 20 and not c.charging else t.TEXT_2)
        else:
            self.battery_chip.configure(text="Akku –", text_color=t.TEXT_2)
        hand = {"left": "Links", "right": "Rechts"}.get(c.hand, c.hand)
        self.hand_chip.configure(text=f"Hand: {hand}" + ("" if self.data["hand"] != "auto" else " (auto)"))
        name = app.band_info().get("name") if app.identity is not None else ""
        if name:
            self.band_chip.configure(text=name)
            self.band_chip.pack(side="left")
        else:
            self.band_chip.pack_forget()
        if app.identity is None:
            self.banner.pack(fill="x", padx=14, pady=(0, 14), before=self.hero)
        else:
            self.banner.pack_forget()
        profiles_key = tuple((pid, p.get("label", pid)) for pid, p in self.data["profiles"].items())
        if profiles_key != self._profiles_key:
            self._profiles_key = profiles_key
            self.profiles.configure(values=[lab for _, lab in profiles_key])
        current = self.data["profiles"].get(c.profile, {}).get("label", c.profile)
        if self.profiles.get() != current:
            self.profiles.set(current)
        (self.mouse_switch.select if c.cursor_on else self.mouse_switch.deselect)()
        (self.pause_switch.select if c.paused else self.pause_switch.deselect)()
        self.mouse_switch.configure(state="normal" if c.connected and not c.paused else "disabled")
        if c.last_action:
            self.action_label.configure(text=c.last_action)
        key = (id(app.config), c.profile, c.cursor_on)
        if key != self._summary_key:
            self._summary_key = key
            self._build_summary()

    def _build_summary(self) -> None:
        for child in self.summary_rows.winfo_children():
            child.destroy()
        c = self.app.controller
        data = self.data
        if c.cursor_on:
            self.summary_title.configure(text="Belegung · Maus-Modus")
            gestures = MOUSE_GESTURES
        else:
            profile = data["profiles"].get(c.profile, {})
            self.summary_title.configure(text=f"Belegung · {profile.get('label', c.profile)}")
            gestures = list(GESTURES)
        self.summary_rows.grid_columnconfigure((0, 1), weight=1, uniform="s")
        for i, gesture in enumerate(gestures):
            action = effective_binding(data, c.profile, c.cursor_on, gesture)
            cell = ctk.CTkFrame(self.summary_rows, fg_color=t.SURFACE_2, corner_radius=10)
            cell.grid(row=i // 2, column=i % 2, sticky="ew", padx=4, pady=4)
            image = gesture_glyph(gesture, 30)
            ctk.CTkLabel(cell, text="", image=ctk.CTkImage(image, image, (30, 30))).pack(side="left", padx=(10, 8),
                                                                                       pady=8)
            texts = ctk.CTkFrame(cell, fg_color="transparent")
            texts.pack(side="left", fill="x", expand=True)
            label(texts, GESTURES[gesture][0], 12, t.TEXT_2).pack(fill="x")
            label(texts, action_text(data, action, "—"), 13,
                  t.TEXT if action != "none" else t.TEXT_3).pack(fill="x")
        if c.cursor_on:
            note = label(self.summary_rows, "Zeigefinger = Linksklick (halten = ziehen) · Mittelfinger = Rechtsklick "
                                            "· Mittelfinger halten = Maus aus", 12, t.TEXT_3)
            note.grid(row=3, column=0, columnspan=2, sticky="w", padx=4, pady=(6, 0))

    def gesture_seen(self, gesture: str) -> None:
        image = gesture_glyph(gesture, 34, active=True)
        self.gesture_icon.configure(image=ctk.CTkImage(image, image, (34, 34)))
        self.gesture_label.configure(text=GESTURES.get(gesture, (gesture,))[0], text_color=t.TEXT)
        if self._gesture_job:
            self.after_cancel(self._gesture_job)
        self._gesture_job = self.after(1500, lambda: self.gesture_label.configure(text_color=t.TEXT_2))


# -- setup ------------------------------------------------------------------------------------

class StepCard(ctk.CTkFrame):
    def __init__(self, master, number: int, title: str, text: str):
        super().__init__(master, fg_color=t.SURFACE, corner_radius=14, border_width=1, border_color=t.BORDER)
        self._number = number
        self.pack(fill="x", padx=14, pady=(0, 14))
        self.grid_columnconfigure(1, weight=1)
        self.badge = ctk.CTkLabel(self, text=str(number), width=34, height=34, corner_radius=17,
                                  fg_color=t.SURFACE_3, text_color=t.TEXT, font=t.font(14, "bold"))
        self.badge.grid(row=0, column=0, sticky="n", padx=(20, 14), pady=20)
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=0, column=1, sticky="ew", padx=(0, 22), pady=18)
        label(body, title, 16, weight="bold").pack(fill="x")
        label(body, text, 12, t.TEXT_2, wraplength=640).pack(fill="x", pady=(2, 10))
        status = ctk.CTkFrame(body, fg_color="transparent")
        status.pack(fill="x")
        self.dot = dot(status, t.OFF, 9)
        self.dot.pack(side="left", padx=(0, 8))
        self.status = label(status, "", 13, wraplength=600)
        self.status.pack(side="left", fill="x", expand=True)
        self.actions = ctk.CTkFrame(body, fg_color="transparent")
        self.actions.pack(fill="x", pady=(12, 0))
        self._key = None

    def set(self, done: bool | None, text: str, color: str) -> None:
        self.badge.configure(text="✓" if done else str(self._number), fg_color=t.OK if done else t.SURFACE_3,
                             text_color=t.PRIMARY_TEXT if done else t.TEXT)
        self.dot.configure(fg_color=color)
        self.status.configure(text=text)

    def buttons(self, key, specs) -> None:
        if key == self._key:
            return
        self._key = key
        for child in self.actions.winfo_children():
            child.destroy()
        for text, command, kind, icon in specs:
            button(self.actions, text, command, kind=kind, icon=icon).pack(side="left", padx=(0, 8))


class SetupPage(Page):
    title = "Einrichtung"
    subtitle = "Einmalig: USB-Stick vorbereiten, mit Meta anmelden und das Band koppeln."

    def __init__(self, window):
        super().__init__(window)
        self.usb = StepCard(self.body, 1, "USB-Bluetooth-Stick",
                            "Das Band nutzt einen Bluetooth-Kanal, den Windows Programmen nicht anbietet. BandControl "
                            "übernimmt deshalb einen eigenen USB-Stick (Realtek RTL8761B, z. B. TP-Link UB500). "
                            "Das eingebaute Bluetooth bleibt unberührt. Der Stick braucht einmalig den "
                            "WinUSB-Treiber (mit Zadig).")
        self.meta = StepCard(self.body, 2, "Mit Meta anmelden",
                             "Das Band akzeptiert nur Geräte, die über ein Meta-Konto als Besitzer eingetragen "
                             "sind. Die Anmeldung läuft auf der echten Meta-Seite in einem eigenen Anmeldefenster.")
        self.pair = StepCard(self.body, 3, "Band koppeln", PAIR_HELP)
        section(self.body, "Gut zu wissen",
                       "BandControl ist inoffiziell und nutzt das von Kinesis nachgebaute Protokoll. Ein "
                       "Firmware-Update von Meta kann es jederzeit stören. Nach dem Koppeln gehört das Band diesem "
                       "PC. Für die Meta AI App oder eine Brille musst du es zurücksetzen und dort neu koppeln.")

    def refresh(self) -> None:
        app = self.app
        usb = app.usb_state
        if usb["ok"]:
            self.usb.set(True, usb["detail"], t.OK)
        elif usb["ok"] is None:
            self.usb.set(False, "Suche Stick …", t.INFO)
        else:
            self.usb.set(False, usb["detail"], t.ERR)
        self.usb.buttons(bool(usb["ok"]), [
            ("Zadig herunterladen", lambda: webbrowser.open(ZADIG_URL), "secondary" if usb["ok"] else "primary",
             "link"),
            ("Anleitung", lambda: info(self, "Stick auf WinUSB umstellen", ZADIG_HELP, 520), "secondary", "info"),
        ])

        if app.signing_in:
            self.meta.set(False, "Warte auf die Anmeldung im Anmeldefenster …", t.INFO)
            self.meta.buttons("signing", [("Abbrechen", app.cancel_sign_in, "secondary", "close")])
        elif app.meta_session is not None:
            self.meta.set(True, "Angemeldet", t.OK)
            self.meta.buttons("in", [("Abmelden", self._sign_out, "ghost", None)])
        elif app.identity is not None:
            self.meta.set(True, "Nicht mehr nötig – das Band ist bereits gekoppelt", t.OK)
            self.meta.buttons("paired", [("Erneut anmelden", self._sign_in, "ghost", None)])
        else:
            self.meta.set(False, "Nicht angemeldet", t.OFF)
            self.meta.buttons("out", [("Mit Meta anmelden", self._sign_in, "primary", "link")])

        c = app.controller
        if app.identity is not None:
            name = app.band_info().get("name") or "Neural Band"
            text = f"Gekoppelt mit {name} · " + ("verbunden" if c.connected else (app.error or c.status_text))
            self.pair.set(True, text, t.OK if c.connected else t.WARN)
            self.pair.buttons("paired", [("Band neu koppeln …", self.window.ask_repair, "danger", None)])
        elif app.meta_session is not None:
            self.pair.set(False, app.error or c.status_text, t.ERR if app.error else t.INFO)
            self.pair.buttons("ready", [])
        else:
            self.pair.set(False, "Erst Schritt 2 abschließen", t.OFF)
            self.pair.buttons("wait", [])

    def _sign_in(self) -> None:
        if not ask(self, "Mit Meta anmelden", META_HELP, ok="Zur Anmeldung"):
            return

        def done(ok: bool, error: str) -> None:
            def show():
                if ok:
                    info(self, "Angemeldet", "Fertig! Bring das Band jetzt in den Kopplungsmodus:\n\n" + PAIR_HELP)
                elif error != "Anmeldung abgebrochen.":
                    info(self, "Anmeldung fehlgeschlagen", error)
                self.refresh()
            self.window.post(show)
        self.app.start_sign_in(done)
        self.refresh()

    def _sign_out(self) -> None:
        if ask(self, "Abmelden", "Die gespeicherte Meta-Sitzung wird gelöscht. Ein bereits gekoppeltes Band "
                                 "funktioniert weiter.", ok="Abmelden"):
            self.app.sign_out()
