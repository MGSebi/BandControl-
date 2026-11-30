"""Custom commands page: a list on the left, the step editor on the right. Changes save automatically."""

from __future__ import annotations

import copy
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from ..commands import CLICKS, STEP_TYPES, check_step
from ..config import GESTURES, new_id
from . import theme as t
from .pages import Page
from .widgets import KeyRecorder, ask, button, card, entry, label, option_menu, prompt

EXAMPLES = ("Beispiele: ein Programm starten, eine Webseite öffnen, eine E-Mail-Signatur tippen oder mehrere "
            "Tastenkürzel hintereinander mit kurzen Pausen.")


class CommandsPage(Page):
    title = "Befehle"
    subtitle = "Eigene Befehle aus mehreren Schritten – danach unter „Belegung“ auf eine Geste legen."

    def __init__(self, window):
        super().__init__(window)
        self.body.grid_columnconfigure(0, minsize=250)
        self.body.grid_columnconfigure(1, weight=1)
        left = card(self.body, width=240)
        left.grid(row=0, column=0, sticky="nsew", padx=(14, 7), pady=(0, 14))
        head = ctk.CTkFrame(left, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(14, 8))
        label(head, "Deine Befehle", 14, weight="bold").pack(side="left")
        button(head, "", self._new, icon="add", height=30).pack(side="right")
        self.list = ctk.CTkFrame(left, fg_color="transparent", width=220)
        self.list.pack(fill="both", expand=True, padx=8, pady=(0, 12))
        self.editor = card(self.body)
        self.editor.grid(row=0, column=1, sticky="nsew", padx=(7, 14), pady=(0, 14))
        self.selected: str | None = next(iter(self.data["commands"]), None)
        self.working: dict | None = None
        self._editing: str | None = "-"
        self._save_job = None
        self._list_key = None
        self._list_buttons: dict[str, ctk.CTkButton] = {}
        self._step_errors: list[ctk.CTkLabel] = []
        self._countdown = None

    def refresh(self) -> None:
        commands = self.data["commands"]
        if self.selected not in commands:
            self.selected = next(iter(commands), None)
        key = tuple((cid, c.get("name", cid)) for cid, c in commands.items()) + (self.selected,)
        if key != self._list_key:
            self._list_key = key
            self._build_list()
        if self._editing != self.selected:
            self._build_editor()
        elif self.working is not None:
            self._update_usage()

    def on_show(self) -> None:
        self._list_key = None
        self.refresh()

    # -- list ------------------------------------------------------------------------------

    def _build_list(self) -> None:
        for child in self.list.winfo_children():
            child.destroy()
        self._list_buttons.clear()
        commands = self.data["commands"]
        if not commands:
            label(self.list, "Noch keine Befehle.\nMit + anlegen.", 12, t.TEXT_3).pack(fill="x", padx=8, pady=8)
        for cid, command in commands.items():
            selected = cid == self.selected
            b = ctk.CTkButton(self.list, text=command.get("name", cid), anchor="w", height=34, corner_radius=8,
                              fg_color=t.SURFACE_3 if selected else "transparent", hover_color=t.SURFACE_2,
                              text_color=t.TEXT if selected else t.TEXT_2, font=t.font(13),
                              command=lambda c=cid: self._choose(c))
            b.pack(fill="x", pady=1)
            self._list_buttons[cid] = b

    def _choose(self, cid: str) -> None:
        self._flush()
        self.selected = cid
        self.refresh()

    def _new(self) -> None:
        self._flush()
        name = prompt(self, "Neuer Befehl", "Wie soll der Befehl heißen? (z. B. „Spotify öffnen“)", ok="Anlegen")
        if not name:
            return
        cid = new_id(name, self.data["commands"])
        command = {"name": name[:40], "steps": [{"type": "run", "value": "", "args": ""}]}
        self.edit(lambda data: data["commands"].__setitem__(cid, command))
        self.selected = cid
        self._editing = "-"
        self.refresh()

    # -- editor ------------------------------------------------------------------------------

    def _build_editor(self) -> None:
        self._editing = self.selected
        for child in self.editor.winfo_children():
            child.destroy()
        if self.selected is None:
            self.working = None
            label(self.editor, "Leg links mit + deinen ersten Befehl an.\n\n" + EXAMPLES, 13, t.TEXT_2,
                  wraplength=520).pack(fill="x", padx=24, pady=24)
            return
        self.working = copy.deepcopy(self.data["commands"][self.selected])
        inner = ctk.CTkFrame(self.editor, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=22, pady=18)
        label(inner, "NAME", 11, t.TEXT_3, weight="bold").pack(fill="x")
        self.name_entry = entry(inner, "Name", width=420)
        self.name_entry.pack(fill="x", pady=(4, 16))
        self.name_entry.insert(0, self.working.get("name", ""))
        self.name_entry.bind("<KeyRelease>", lambda event: self._name_changed())
        label(inner, "SCHRITTE", 11, t.TEXT_3, weight="bold").pack(fill="x")
        label(inner, "Werden der Reihe nach ausgeführt.", 12, t.TEXT_3).pack(fill="x")
        self.steps_frame = ctk.CTkFrame(inner, fg_color="transparent")
        self.steps_frame.pack(fill="x", pady=(6, 0))
        self._build_steps()
        button(inner, "Schritt hinzufügen", self._add_step, kind="ghost", icon="add").pack(anchor="w", pady=(8, 0))
        self.usage = label(inner, "", 12, t.TEXT_3, wraplength=520)
        self.usage.pack(fill="x", pady=(16, 0))
        footer = ctk.CTkFrame(inner, fg_color="transparent")
        footer.pack(fill="x", pady=(14, 0))
        self.test_button = button(footer, "Testen", self._test, icon="play")
        self.test_button.pack(side="left")
        button(footer, "Auf Geste legen", lambda: self.window.show_page("bindings"), kind="ghost",
               icon="bindings").pack(side="left", padx=(8, 0))
        button(footer, "Löschen", self._delete, kind="danger", icon="delete").pack(side="right")
        self._update_usage()

    def _build_steps(self) -> None:
        for child in self.steps_frame.winfo_children():
            child.destroy()
        self._step_errors = []
        labels = [v[0] for v in STEP_TYPES.values()]
        steps = self.working["steps"]
        if not steps:
            label(self.steps_frame, "Keine Schritte.", 12, t.TEXT_3).pack(fill="x", pady=4)
        for i, step in enumerate(steps):
            box = ctk.CTkFrame(self.steps_frame, fg_color=t.SURFACE_2, corner_radius=10)
            box.pack(fill="x", pady=3)
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=(8, 2))
            label(row, f"{i + 1}", 13, t.TEXT_3, width=18).pack(side="left")
            kind = option_menu(row, labels, width=200, command=lambda v, s=step: self._type_changed(s, v))
            kind.set(STEP_TYPES.get(step.get("type"), ("?",))[0])
            kind.pack(side="left", padx=(4, 8))
            for icon, command, enabled in (("delete", lambda n=i: self._remove(n), True),
                                           ("down", lambda n=i: self._move(n, 1), i < len(steps) - 1),
                                           ("up", lambda n=i: self._move(n, -1), i > 0)):
                b = button(row, "", command, kind="ghost", icon=icon, height=30)
                b.pack(side="right")
                if not enabled:
                    b.configure(state="disabled")
            value_row = ctk.CTkFrame(box, fg_color="transparent")
            value_row.pack(fill="x", padx=(32, 10), pady=(2, 4))
            self._value_widget(value_row, step)
            error = label(box, "", 12, t.ERR)
            ctk.CTkFrame(box, height=6, fg_color="transparent").pack(fill="x")
            self._step_errors.append(error)
        self._validate()

    def _value_widget(self, row, step: dict) -> None:
        kind = step.get("type")
        if kind == "click":
            if step.get("value") not in CLICKS:
                step["value"] = "left"
            menu = option_menu(row, list(CLICKS.values()), width=180,
                               command=lambda v: self._set(step, "value",
                                                           next(k for k, x in CLICKS.items() if x == v)))
            menu.set(CLICKS[step["value"]])
            menu.pack(side="left")
            return
        field = entry(row, STEP_TYPES.get(kind, ("", ""))[1], width=300)
        field.pack(side="left", fill="x", expand=True)
        if step.get("value"):
            field.insert(0, str(step.get("value")))
        field.bind("<KeyRelease>", lambda event: self._set(step, "value", field.get()))
        if kind == "keys":
            def record():
                combo = KeyRecorder(self, str(step.get("value", ""))).present()
                if combo:
                    field.delete(0, "end")
                    field.insert(0, combo)
                    self._set(step, "value", combo)
            button(row, "Aufnehmen", record, icon="record").pack(side="left", padx=(8, 0))
        elif kind == "run":
            def browse():
                path = filedialog.askopenfilename(parent=self, title="Programm oder Datei wählen")
                if path:
                    path = str(Path(path))
                    field.delete(0, "end")
                    field.insert(0, path)
                    self._set(step, "value", path)
            button(row, "", browse, icon="folder", height=32).pack(side="left", padx=(8, 0))
            args = entry(row, "Argumente (optional)", width=150)
            args.pack(side="left", padx=(8, 0))
            if step.get("args"):
                args.insert(0, str(step["args"]))
            args.bind("<KeyRelease>", lambda event: self._set(step, "args", args.get()))

    def _set(self, step: dict, key: str, value) -> None:
        step[key] = value
        self._validate()
        self._schedule_save()

    def _validate(self) -> None:
        for step, error in zip(self.working["steps"], self._step_errors):
            empty = not str(step.get("value", "")).strip() and step.get("type") != "click"
            problem = None if empty else check_step(step)
            error.configure(text=problem or "")
            if problem and not error.winfo_ismapped():
                error.pack(fill="x", padx=32, pady=(0, 2))
            elif not problem:
                error.pack_forget()

    def _type_changed(self, step: dict, text: str) -> None:
        kind = next(k for k, v in STEP_TYPES.items() if v[0] == text)
        if kind == step.get("type"):
            return
        step.update({"type": kind, "value": {"click": "left", "wait": "300"}.get(kind, ""), "args": ""})
        self._build_steps()
        self._schedule_save()

    def _add_step(self) -> None:
        self.working["steps"].append({"type": "keys", "value": "", "args": ""})
        self._build_steps()
        self._schedule_save()

    def _move(self, index: int, delta: int) -> None:
        steps = self.working["steps"]
        steps[index], steps[index + delta] = steps[index + delta], steps[index]
        self._build_steps()
        self._schedule_save()

    def _remove(self, index: int) -> None:
        del self.working["steps"][index]
        self._build_steps()
        self._schedule_save()

    def _name_changed(self) -> None:
        name = self.name_entry.get().strip()
        if name:
            self.working["name"] = name[:40]
            found = self._list_buttons.get(self.selected)
            if found:
                found.configure(text=name[:40])
            self._schedule_save()

    def _schedule_save(self) -> None:
        if self._save_job:
            self.after_cancel(self._save_job)
        self._save_job = self.after(500, self._flush)

    def _flush(self) -> None:
        if self._save_job:
            self.after_cancel(self._save_job)
            self._save_job = None
        if self.working is None or self._editing not in self.data["commands"]:
            return
        if self.data["commands"][self._editing] == self.working:
            return
        cid, command = self._editing, copy.deepcopy(self.working)
        self.edit(lambda data: data["commands"].__setitem__(cid, command))

    def _update_usage(self) -> None:
        if not self.selected or not hasattr(self, "usage") or not self.usage.winfo_exists():
            return
        value = f"cmd:{self.selected}"
        places = []
        for pid, profile in self.data["profiles"].items():
            places += [f"{profile.get('label', pid)} › {GESTURES[g][0]}" for g in GESTURES if profile.get(g) == value]
        for key, title in (("everywhere", "Überall"), ("mouse_mode", "Maus-Modus")):
            places += [f"{title} › {GESTURES[g][0]}" for g, a in self.data[key].items() if a == value and g in GESTURES]
        self.usage.configure(text=("Liegt auf: " + ", ".join(places)) if places else
                             "Noch keiner Geste zugeordnet – unter „Belegung“ eine Geste wählen und den Befehl "
                             "aus der Liste „Eigene Befehle“ nehmen.")

    def _test(self) -> None:
        self._flush()
        if not self._countdown:
            self._tick(3)

    def _tick(self, n: int) -> None:
        if not self.test_button.winfo_exists():
            self._countdown = None
            return
        if n == 0:
            self._countdown = None
            self.test_button.configure(text="Testen")
            if self.selected:
                self.app.run_command(self.selected)
            return
        self.test_button.configure(text=f"Startet in {n} s – Zielfenster anklicken")
        self._countdown = self.after(1000, lambda: self._tick(n - 1))

    def _delete(self) -> None:
        cid = self.selected
        name = self.data["commands"][cid].get("name", cid)
        if not ask(self, "Befehl löschen", f"Befehl „{name}“ löschen? Gesten, die ihn nutzen, werden auf „Nichts“ "
                                          "gesetzt.", ok="Löschen", danger=True):
            return
        if self._save_job:
            self.after_cancel(self._save_job)
            self._save_job = None
        self.working = None
        self.edit(lambda data: data["commands"].pop(cid, None))
        self.selected = None
        self._editing = "-"
        self.refresh()
