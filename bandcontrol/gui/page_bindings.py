"""Bindings page: what each gesture does, per profile, everywhere and in mouse mode."""

from __future__ import annotations

import copy

import customtkinter as ctk

from ..config import DIAL_MODES, GESTURES, MOUSE_GESTURES, new_id
from . import theme as t
from .artwork import gesture_glyph
from .pages import Page, section
from .widgets import action_text, ask, button, card, info, label, pick_action, prompt, segmented


class BindingsPage(Page):
    title = "Belegung"
    subtitle = "Lege fest, was jede Geste tut – pro Profil, überall oder im Maus-Modus."

    EVERYWHERE = "Überall"
    MOUSE = "Maus-Modus"

    def __init__(self, window):
        super().__init__(window)
        top = ctk.CTkFrame(self.body, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(0, 10))
        self.scopes = segmented(top, ["–"], command=self._select)
        self.scopes.pack(side="left")
        button(top, "Neues Profil", self._new_profile, icon="add").pack(side="right")
        tools = ctk.CTkFrame(self.body, fg_color="transparent")
        tools.pack(fill="x", padx=14, pady=(0, 10))
        self.hint = label(tools, "", 12, t.TEXT_2, wraplength=420)
        self.hint.pack(side="left", fill="x", expand=True)
        self.tool_buttons = ctk.CTkFrame(tools, fg_color="transparent")
        self.tool_buttons.pack(side="right")
        button(self.tool_buttons, "Umbenennen", self._rename, kind="ghost", icon="edit").pack(side="left")
        button(self.tool_buttons, "Duplizieren", self._duplicate, kind="ghost", icon="copy").pack(side="left")
        self.start_button = button(self.tool_buttons, "Als Startprofil", self._make_start, kind="ghost",
                                   icon="check")
        self.start_button.pack(side="left")
        button(self.tool_buttons, "Löschen", self._delete, kind="ghost", icon="delete").pack(side="left")
        self.rows_card = card(self.body)
        self.rows_card.pack(fill="x", padx=14, pady=(0, 14))
        section(self.body, "So funktionieren die Gesten",
                "Wischen: Daumen über die Seite des Zeigefingers streichen. Tippen: Daumen kurz an Zeige- oder "
                "Mittelfinger. Halten: Daumen am Mittelfinger ca. 1 Sekunde halten. Pinch + Drehen: Zeigefinger "
                "halten und das Handgelenk drehen. Mach eine Geste – die passende Zeile leuchtet kurz auf.")
        self.scope = "profile:" + self.app.controller.profile
        self._scope_labels: dict[str, str] = {}
        self._rows: dict[str, tuple[ctk.CTkFrame, ctk.CTkButton]] = {}
        self._built = None
        self._config_id = None

    # -- scope ---------------------------------------------------------------------------

    def _scope_values(self) -> dict[str, str]:
        values = {p.get("label", pid): f"profile:{pid}" for pid, p in self.data["profiles"].items()}
        values[self.EVERYWHERE] = "everywhere"
        values[self.MOUSE] = "mouse"
        return values

    def _select(self, value: str) -> None:
        self.scope = self._scope_labels.get(value, self.scope)
        self.refresh()

    @property
    def profile_id(self) -> str | None:
        return self.scope[8:] if self.scope.startswith("profile:") else None

    def refresh(self) -> None:
        values = self._scope_values()
        if self.scope not in values.values():
            self.scope = "profile:" + next(iter(self.data["profiles"]))
            self._built = None
        if values != self._scope_labels:
            self._scope_labels = values
            self.scopes.configure(values=list(values))
        current = next(k for k, v in values.items() if v == self.scope)
        if self.scopes.get() != current:
            self.scopes.set(current)
        pid = self.profile_id
        if pid:
            self.tool_buttons.pack(side="right")
            is_start = self.data["start_profile"] == pid
            self.start_button.configure(state="disabled" if is_start else "normal",
                                        text="Startprofil" if is_start else "Als Startprofil")
            self.hint.configure(text="Gilt, wenn dieses Profil aktiv ist. Belegungen unter „Überall“ haben Vorrang.")
        else:
            self.tool_buttons.pack_forget()
            self.hint.configure(
                text="Gilt in jedem Profil, außer bei „— (Profil entscheidet)“. Mittelfinger halten gilt auch im "
                     "Maus-Modus." if self.scope == "everywhere" else
                "Unterarm bewegt den Zeiger. Zeigefinger = Linksklick (halten = ziehen), Mittelfinger = "
                "Rechtsklick – diese sind fest belegt.")
        if self._built != self.scope:
            self._build()
        elif self._config_id != id(self.app.config):
            self._update_texts()
        self._config_id = id(self.app.config)

    def _section(self, data: dict | None = None) -> dict:
        data = data if data is not None else self.data
        pid = self.profile_id
        if pid:
            return data["profiles"][pid]
        return data["everywhere" if self.scope == "everywhere" else "mouse_mode"]

    def _gestures(self) -> list[str]:
        return MOUSE_GESTURES if self.scope == "mouse" else list(GESTURES)

    def _none_label(self) -> str:
        return "— (Profil entscheidet)" if self.scope == "everywhere" else "Nichts"

    def _build(self) -> None:
        self._built = self.scope
        for child in self.rows_card.winfo_children():
            child.destroy()
        self._rows.clear()
        values = self._section()
        for i, gesture in enumerate(self._gestures()):
            row = ctk.CTkFrame(self.rows_card, fg_color="transparent", corner_radius=10)
            row.pack(fill="x", padx=10, pady=(10 if i == 0 else 2, 2))
            image = gesture_glyph(gesture, 38)
            ctk.CTkLabel(row, text="", image=ctk.CTkImage(image, image, (38, 38))).pack(side="left", padx=(10, 12),
                                                                                      pady=8)
            texts = ctk.CTkFrame(row, fg_color="transparent")
            texts.pack(side="left", fill="x", expand=True)
            name, hint = GESTURES[gesture]
            label(texts, name, 14).pack(fill="x")
            label(texts, hint, 12, t.TEXT_3).pack(fill="x")
            pick = ctk.CTkButton(row, text="", width=300, height=34, corner_radius=9, anchor="w",
                                 fg_color=t.SURFACE_2, hover_color=t.SURFACE_3, font=t.font(13), text_color=t.TEXT,
                                 command=lambda g=gesture: self._pick(g))
            pick.pack(side="right", padx=10)
            self._rows[gesture] = (row, pick)
            self._set_text(gesture, pick, values.get(gesture, "none"))
        if self.profile_id:
            ctk.CTkFrame(self.rows_card, height=1, fg_color=t.BORDER).pack(fill="x", padx=20, pady=(8, 4))
            row = ctk.CTkFrame(self.rows_card, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=(2, 12))
            texts = ctk.CTkFrame(row, fg_color="transparent")
            texts.pack(side="left", fill="x", expand=True, padx=(10, 0))
            label(texts, "Pinch + Drehen", 14).pack(fill="x")
            label(texts, "Zeigefinger halten und Handgelenk drehen", 12, t.TEXT_3).pack(fill="x")
            dial = segmented(row, list(DIAL_MODES.values()), command=self._dial)
            dial.pack(side="right", padx=10)
            dial.set(DIAL_MODES.get(values.get("dial", "none"), "Aus"))
        else:
            ctk.CTkFrame(self.rows_card, height=8, fg_color="transparent").pack()

    def _overridden(self, gesture: str) -> str | None:
        """In a profile: the action from "Überall" that wins over this profile's binding."""
        if not self.profile_id:
            return None
        value = self.data["everywhere"].get(gesture, "none")
        return value if value != "none" else None

    def _set_text(self, gesture: str, pick: ctk.CTkButton, value: str) -> None:
        override = self._overridden(gesture)
        if override:
            pick.configure(text="  " + action_text(self.data, override) + "  · Überall   ▾", text_color=t.TEXT_2)
            return
        pick.configure(text="  " + action_text(self.data, value, self._none_label()) + "   ▾",
                       text_color=t.TEXT if value != "none" else t.TEXT_3)

    def _update_texts(self) -> None:
        values = self._section()
        for gesture, (row, pick) in self._rows.items():
            self._set_text(gesture, pick, values.get(gesture, "none"))

    def _pick(self, gesture: str) -> None:
        if self._overridden(gesture):
            if ask(self, "Unter „Überall“ belegt", f"„{GESTURES[gesture][0]}“ ist unter „Überall“ belegt und gilt "
                                                 "damit in jedem Profil. Dort ändern?", ok="Zu „Überall“"):
                self.scope = "everywhere"
                self.refresh()
            return
        current = self._section().get(gesture, "none")
        value = pick_action(self, self.data, current, self._none_label())
        if value is None or value == current:
            return
        self.edit(lambda data: self._section(data).__setitem__(gesture, value))

    def _dial(self, text: str) -> None:
        mode = next(k for k, v in DIAL_MODES.items() if v == text)
        if self._section().get("dial") != mode:
            self.edit(lambda data: self._section(data).__setitem__("dial", mode))

    # -- profiles --------------------------------------------------------------------------

    def _unique_label(self, text: str, skip: str | None = None) -> str:
        taken = {p.get("label", pid) for pid, p in self.data["profiles"].items() if pid != skip}
        taken |= {self.EVERYWHERE, self.MOUSE}
        candidate, n = text, 2
        while candidate in taken:
            candidate = f"{text} {n}"
            n += 1
        return candidate

    def _new_profile(self) -> None:
        name = prompt(self, "Neues Profil", "Wie soll das Profil heißen? (z. B. „Spiele“ oder „Musik“)", ok="Anlegen")
        if not name:
            return
        name = self._unique_label(name[:30])
        pid = new_id(name, self.data["profiles"])
        profile = {"label": name, "dial": "none"}
        profile.update({g: "none" for g in GESTURES if g not in ("middle_hold", "middle_doubletap")})
        self.edit(lambda data: data["profiles"].__setitem__(pid, profile))
        self.scope = f"profile:{pid}"
        self.refresh()

    def _rename(self) -> None:
        pid = self.profile_id
        old = self.data["profiles"][pid].get("label", pid)
        name = prompt(self, "Profil umbenennen", "Neuer Name:", old, ok="Umbenennen")
        if not name or name == old:
            return
        name = self._unique_label(name[:30], skip=pid)
        self.edit(lambda data: data["profiles"][pid].__setitem__("label", name))

    def _duplicate(self) -> None:
        pid = self.profile_id
        source = copy.deepcopy(self.data["profiles"][pid])
        source["label"] = self._unique_label(source.get("label", pid) + " (Kopie)")
        new = new_id(source["label"], self.data["profiles"])
        self.edit(lambda data: data["profiles"].__setitem__(new, source))
        self.scope = f"profile:{new}"
        self.refresh()

    def _make_start(self) -> None:
        pid = self.profile_id
        self.edit(lambda data: data.__setitem__("start_profile", pid))

    def _delete(self) -> None:
        pid = self.profile_id
        if len(self.data["profiles"]) <= 1:
            info(self, "Profil löschen", "Das letzte Profil kann nicht gelöscht werden.")
            return
        name = self.data["profiles"][pid].get("label", pid)
        if not ask(self, "Profil löschen", f"Profil „{name}“ wirklich löschen?", ok="Löschen", danger=True):
            return

        def mutate(data):
            del data["profiles"][pid]
            if data["start_profile"] == pid:
                data["start_profile"] = next(iter(data["profiles"]))
        self.edit(mutate)
        self.scope = "profile:" + self.data["start_profile"]
        self.refresh()

    def gesture_seen(self, gesture: str) -> None:
        found = self._rows.get(gesture)
        if not found:
            return
        row = found[0]
        row.configure(fg_color=t.FLASH)
        self.after(700, lambda: row.winfo_exists() and row.configure(fg_color="transparent"))
