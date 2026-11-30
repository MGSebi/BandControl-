"""Reusable widgets: cards, buttons, modal dialogs, the action picker and the key recorder."""

from __future__ import annotations

import sys
from typing import Callable

import customtkinter as ctk

from ..actions import VK, parse_combo
from ..config import ACTION_GROUPS, ACTIONS, describe_action, format_combo
from . import theme as t


def card(master, **kwargs) -> ctk.CTkFrame:
    options = dict(fg_color=t.SURFACE, corner_radius=14, border_width=1, border_color=t.BORDER)
    options.update(kwargs)
    return ctk.CTkFrame(master, **options)


def label(master, text: str = "", size: int = 13, color: str = t.TEXT, weight: str = "normal", **kwargs):
    kwargs.setdefault("anchor", "w")
    kwargs.setdefault("justify", "left")
    return ctk.CTkLabel(master, text=text, text_color=color, font=t.font(size, weight), **kwargs)


def button(master, text: str, command: Callable | None = None, kind: str = "secondary", icon: str | None = None,
           width: int = 0, height: int = 34, **kwargs) -> ctk.CTkButton:
    styles = {
        "primary": (t.PRIMARY, t.PRIMARY_HOVER, t.PRIMARY_TEXT, "#3a3a3f"),
        "secondary": (t.SURFACE_3, "#38383e", t.TEXT, t.TEXT_3),
        "ghost": ("transparent", t.SURFACE_2, t.TEXT_2, t.TEXT_3),
        "danger": (t.DANGER, t.DANGER_HOVER, t.DANGER_TEXT, t.TEXT_3),
    }
    fg, hover, text_color, icon_color = styles[kind]
    image = t.icon(icon, 16, t.PRIMARY_TEXT if kind == "primary" else text_color) if icon else None
    options = dict(text=text, command=command, fg_color=fg, hover_color=hover, text_color=text_color,
                   text_color_disabled=t.TEXT_3, corner_radius=9, height=height, font=t.font(13, "bold"
                   if kind == "primary" else "normal"), image=image, compound="left")
    if width:
        options["width"] = width
    elif not text:
        options["width"] = height
    else:
        options["width"] = 0
    options.update(kwargs)
    return ctk.CTkButton(master, **options)


def switch(master, text: str, command: Callable | None = None, **kwargs) -> ctk.CTkSwitch:
    return ctk.CTkSwitch(master, text=text, command=command, font=t.font(13), text_color=t.TEXT,
                         fg_color=t.SURFACE_3, progress_color="#bdbdc4", button_color="#f4f4f5",
                         button_hover_color="#ffffff", switch_width=40, switch_height=20, **kwargs)


def segmented(master, values: list[str], command: Callable | None = None, **kwargs) -> ctk.CTkSegmentedButton:
    return ctk.CTkSegmentedButton(master, values=values, command=command, font=t.font(13), height=32,
                                  fg_color=t.SURFACE_2, selected_color="#3b3b41",
                                  selected_hover_color="#44444b", unselected_color=t.SURFACE_2,
                                  unselected_hover_color=t.HOVER, text_color=t.TEXT, corner_radius=9, **kwargs)


def option_menu(master, values: list[str], command: Callable | None = None, width: int = 200, **kwargs):
    return ctk.CTkOptionMenu(master, values=values, command=command, width=width, height=32, corner_radius=9,
                             fg_color=t.SURFACE_2, button_color=t.SURFACE_3, button_hover_color="#38383e",
                             text_color=t.TEXT, dropdown_fg_color=t.SURFACE_2, dropdown_hover_color=t.SURFACE_3,
                             dropdown_text_color=t.TEXT, font=t.font(13), dropdown_font=t.font(13), **kwargs)


def entry(master, placeholder: str = "", width: int = 200, **kwargs) -> ctk.CTkEntry:
    return ctk.CTkEntry(master, placeholder_text=placeholder, width=width, height=32, corner_radius=9,
                        fg_color=t.SURFACE_2, border_color=t.BORDER, border_width=1, text_color=t.TEXT,
                        placeholder_text_color=t.TEXT_3, font=t.font(13), **kwargs)


def slider(master, from_: float, to: float, command: Callable | None = None, steps: int | None = None, **kwargs):
    return ctk.CTkSlider(master, from_=from_, to=to, number_of_steps=steps, command=command, height=18,
                         fg_color=t.SURFACE_3, progress_color="#9d9da5", button_color="#f4f4f5",
                         button_hover_color="#ffffff", **kwargs)


def dot(master, color: str, size: int = 10) -> ctk.CTkFrame:
    return ctk.CTkFrame(master, width=size, height=size, corner_radius=size // 2, fg_color=color)


def chip(master, text: str, color: str = t.TEXT_2) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, fg_color=t.SURFACE_2, corner_radius=8, text_color=color,
                        font=t.font(12), height=26, padx=10)


def scroll_area(master) -> ctk.CTkScrollableFrame:
    return ctk.CTkScrollableFrame(master, fg_color="transparent", scrollbar_button_color=t.SURFACE_3,
                                  scrollbar_button_hover_color="#3a3a40", corner_radius=0)


# -- dialogs ------------------------------------------------------------------------------

class Dialog(ctk.CTkToplevel):
    """A modal window centered over its parent."""

    def __init__(self, parent, title: str, width: int = 460, height: int | None = None):
        super().__init__(parent, fg_color=t.BG)
        self.withdraw()
        self.title(title)
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.result = None
        self._size = (width, height)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda event: self.cancel())
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=24, pady=22)

    def present(self):
        self.update_idletasks()
        parent = self.master.winfo_toplevel()
        width = self._size[0]
        height = self._size[1] or self.winfo_reqheight()
        scale = self._get_window_scaling() if hasattr(self, "_get_window_scaling") else 1
        try:
            px = parent.winfo_rootx() + (parent.winfo_width() - width * scale) / 2
            py = parent.winfo_rooty() + (parent.winfo_height() - height * scale) / 3
        except Exception:
            px, py = 200, 200
        self.geometry(f"{width}x{height}+{max(0, int(px))}+{max(0, int(py))}")
        self.deiconify()
        self.lift()
        self.after(250, self._icon)
        try:
            self.wait_visibility()
            self.grab_set()
        except Exception:
            pass
        self.focus_force()
        self.wait_window()
        return self.result

    def _icon(self):
        path = getattr(self.master.winfo_toplevel(), "icon_path", None)
        if path:
            try:
                self.iconbitmap(path)
            except Exception:
                pass

    def done(self, result):
        self.result = result
        self.grab_release()
        self.destroy()

    def cancel(self):
        self.done(None)

    def buttons(self, *specs):
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", pady=(18, 0))
        for text, command, kind in reversed(specs):
            button(row, text, command, kind=kind).pack(side="right", padx=(8, 0))
        return row


def ask(parent, title: str, text: str, ok: str = "OK", cancel: str = "Abbrechen", danger: bool = False) -> bool:
    dialog = Dialog(parent, title)
    label(dialog.body, title, 17, weight="bold").pack(fill="x")
    label(dialog.body, text, 13, t.TEXT_2, wraplength=410).pack(fill="x", pady=(8, 0))
    dialog.buttons((cancel, dialog.cancel, "secondary"), (ok, lambda: dialog.done(True),
                                                          "danger" if danger else "primary"))
    dialog.bind("<Return>", lambda event: dialog.done(True))
    return bool(dialog.present())


def info(parent, title: str, text: str, width: int = 460) -> None:
    dialog = Dialog(parent, title, width)
    label(dialog.body, title, 17, weight="bold").pack(fill="x")
    label(dialog.body, text, 13, t.TEXT_2, wraplength=width - 50).pack(fill="x", pady=(8, 0))
    dialog.buttons(("OK", lambda: dialog.done(True), "primary"))
    dialog.bind("<Return>", lambda event: dialog.done(True))
    dialog.present()


def prompt(parent, title: str, text: str, initial: str = "", ok: str = "OK") -> str | None:
    dialog = Dialog(parent, title)
    label(dialog.body, title, 17, weight="bold").pack(fill="x")
    label(dialog.body, text, 13, t.TEXT_2, wraplength=410).pack(fill="x", pady=(8, 10))
    field = entry(dialog.body, width=410)
    field.pack(fill="x")
    field.insert(0, initial)
    field.select_range(0, "end")

    def accept(*_):
        value = field.get().strip()
        if value:
            dialog.done(value)
    dialog.buttons(("Abbrechen", dialog.cancel, "secondary"), (ok, accept, "primary"))
    field.bind("<Return>", accept)
    dialog.after(120, field.focus_set)
    return dialog.present()


# -- key recorder --------------------------------------------------------------------------

_VK_NAMES: dict[int, str] = {}
for _name, _code in VK.items():
    _VK_NAMES.setdefault(_code, _name)
_VK_NAMES.update({0x5C: "win", 0xA0: "shift", 0xA1: "shift", 0xA2: "ctrl", 0xA3: "ctrl", 0xA4: "alt", 0xA5: "alt",
                  0x6B: "plus", 0x6D: "minus"})
_TK_NAMES = {"Control_L": "ctrl", "Control_R": "ctrl", "Shift_L": "shift", "Shift_R": "shift", "Alt_L": "alt",
             "Alt_R": "alt", "Win_L": "win", "Win_R": "win", "Super_L": "win", "Super_R": "win", "Return": "enter",
             "Escape": "esc", "BackSpace": "backspace", "Prior": "pageup", "Next": "pagedown", "Print": "printscreen",
             "Caps_Lock": "capslock", "App": "apps"}
MODIFIERS = ["ctrl", "win", "alt", "shift"]


def key_name(event) -> str | None:
    if sys.platform == "win32" and event.keycode in _VK_NAMES:
        return _VK_NAMES[event.keycode]
    sym = event.keysym
    if sym in _TK_NAMES:
        return _TK_NAMES[sym]
    sym = sym.lower()
    return sym if sym in VK else None


def combo_text(keys: list[str]) -> str:
    mods = [m for m in MODIFIERS if m in keys]
    rest = [k for k in keys if k not in MODIFIERS]
    return "+".join(mods + rest)


class KeyRecorder(Dialog):
    """Press a key combination; it is shown and can be edited by hand."""

    def __init__(self, parent, initial: str = ""):
        super().__init__(parent, "Tastenkombination", 480)
        self._down: list[str] = []
        self._combo: list[str] = []
        label(self.body, "Tastenkombination aufnehmen", 17, weight="bold").pack(fill="x")
        label(self.body, "Drück jetzt die gewünschten Tasten gleichzeitig. Kombinationen, die Windows selbst "
                         "abfängt (z. B. mit der Win-Taste), kannst du unten auch von Hand eintragen, "
                         "z. B. win+shift+s.", 13, t.TEXT_2, wraplength=430).pack(fill="x", pady=(8, 14))
        self.display = ctk.CTkLabel(self.body, text=format_combo(initial) if initial else "…", height=64,
                                    fg_color=t.SURFACE_2, corner_radius=12, text_color=t.TEXT,
                                    font=t.font(22, "bold"))
        self.display.pack(fill="x")
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", pady=(12, 0))
        self.field = entry(row, "z. B. ctrl+shift+t", width=300)
        self.field.pack(side="left", fill="x", expand=True)
        self.field.insert(0, initial)
        self.field.bind("<KeyRelease>", self._typed)
        self.error = label(self.body, "", 12, t.ERR)
        self.error.pack(fill="x", pady=(6, 0))
        self.buttons(("Abbrechen", self.cancel, "secondary"), ("Übernehmen", self.accept, "primary"))
        self.bind("<KeyPress>", self._press)
        self.bind("<KeyRelease>", self._release)
        self.after(150, self.focus_force)

    def _typed(self, event=None):
        text = self.field.get().strip()
        try:
            parse_combo(text)
            self.display.configure(text=format_combo(text))
            self.error.configure(text="")
        except ValueError as error:
            self.error.configure(text=str(error) if text else "")

    def _press(self, event):
        if event.widget is self.field._entry:
            return
        name = key_name(event)
        if not name:
            return "break"
        if not self._down:
            self._combo = []
        if name not in self._down:
            self._down.append(name)
        if name not in self._combo:
            self._combo.append(name)
        text = combo_text(self._combo)
        self.display.configure(text=format_combo(text))
        self.field.delete(0, "end")
        self.field.insert(0, text)
        self.error.configure(text="")
        return "break"

    def _release(self, event):
        if event.widget is self.field._entry:
            return
        name = key_name(event)
        if name in self._down:
            self._down.remove(name)
        return "break"

    def accept(self):
        text = self.field.get().strip().lower()
        try:
            parse_combo(text)
        except ValueError as error:
            self.error.configure(text=str(error))
            return
        self.done(text)


# -- action picker ---------------------------------------------------------------------------

class ActionPicker(Dialog):
    """Choose what a gesture does: built-in actions, custom commands, profiles or any key combo."""

    def __init__(self, parent, data: dict, current: str, allow_none_label: str = "Nichts"):
        super().__init__(parent, "Aktion wählen", 560, 640)
        self.data = data
        self.current = current
        label(self.body, "Aktion wählen", 17, weight="bold").pack(fill="x")
        top = ctk.CTkFrame(self.body, fg_color="transparent")
        top.pack(fill="x", pady=(10, 8))
        self.search = entry(top, "Suchen …", width=330)
        self.search.pack(side="left", fill="x", expand=True)
        self.search.bind("<KeyRelease>", lambda event: self._schedule())
        button(top, "Eigene Tasten …", self._keys, icon="record").pack(side="left", padx=(8, 0))
        self.list = scroll_area(self.body)
        self.list.pack(fill="both", expand=True)
        self._items: list[tuple[ctk.CTkBaseClass, str, str | None]] = []  # widget, search text, group
        self._headers: dict[str, ctk.CTkLabel] = {}
        self._job = None
        groups: list[tuple[str, list[tuple[str, str]]]] = [("", [("none", allow_none_label)])]
        if current.startswith("keys:"):
            groups[0][1].append((current, f"Tasten: {format_combo(current[5:])}"))
        commands = [(f"cmd:{cid}", c.get("name", cid)) for cid, c in data.get("commands", {}).items()]
        if commands:
            groups.append(("Eigene Befehle", commands))
        for name, names in ACTION_GROUPS:
            groups.append((name, [(a, ACTIONS[a][0]) for a in names]))
        profiles = [(f"profile:{pid}", f"Zu Profil „{p.get('label', pid)}“ wechseln")
                    for pid, p in data.get("profiles", {}).items()]
        groups.append(("Profil wählen", profiles))
        for group, items in groups:
            if group:
                header = label(self.list, group.upper(), 11, t.TEXT_3, weight="bold")
                header.pack(fill="x", padx=6, pady=(14, 4))
                self._headers[group] = header
                self._items.append((header, "", group))
            for value, text in items:
                selected = value == current
                widget = ctk.CTkButton(
                    self.list, text=("✓  " if selected else "     ") + text, anchor="w", height=32, corner_radius=8,
                    fg_color=t.SURFACE_3 if selected else "transparent", hover_color=t.SURFACE_2,
                    text_color=t.TEXT, font=t.font(13, "bold" if selected else "normal"),
                    command=lambda v=value: self.done(v))
                widget.pack(fill="x", padx=2, pady=1)
                self._items.append((widget, f"{text} {group} {value}".lower(), group))
        self.buttons(("Abbrechen", self.cancel, "secondary"))
        self.after(150, self.search.focus_set)

    def _schedule(self):
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(120, self._filter)

    def _filter(self):
        query = self.search.get().strip().lower()
        visible_groups = set()
        for widget, text, group in self._items:
            if text and (not query or all(part in text for part in query.split())):
                visible_groups.add(group)
        for widget, text, group in self._items:
            widget.pack_forget()
        for widget, text, group in self._items:
            if not text:
                if group in visible_groups:
                    widget.pack(fill="x", padx=6, pady=(14, 4))
            elif not query or all(part in text for part in query.split()):
                widget.pack(fill="x", padx=2, pady=1)

    def _keys(self):
        initial = self.current[5:] if self.current.startswith("keys:") else ""
        combo = KeyRecorder(self, initial).present()
        if combo:
            self.done(f"keys:{combo}")


def pick_action(parent, data: dict, current: str, allow_none_label: str = "Nichts") -> str | None:
    return ActionPicker(parent, data, current, allow_none_label).present()


def action_text(data: dict, value: str, none_label: str = "Nichts") -> str:
    return none_label if value == "none" else describe_action(value, data)
