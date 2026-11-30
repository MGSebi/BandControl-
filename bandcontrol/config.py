"""Settings: profiles, gesture bindings, custom commands and cursor tuning, stored as JSON."""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import sys
import uuid
from pathlib import Path

log = logging.getLogger("bandcontrol.config")


def app_dir() -> Path:
    override = os.environ.get("BANDCONTROL_HOME")
    if override:
        path = Path(override)
    else:
        base = os.environ.get("APPDATA") if sys.platform == "win32" else None
        path = Path(base) / "BandControl" if base else Path.home() / ".bandcontrol"
    path.mkdir(parents=True, exist_ok=True)
    return path


# Gestures the band reports, in display order: key -> (label, short hint).
GESTURES: dict[str, tuple[str, str]] = {
    "swipe_left": ("Daumen-Wisch links", "Daumen über den Zeigefinger nach links"),
    "swipe_right": ("Daumen-Wisch rechts", "Daumen über den Zeigefinger nach rechts"),
    "swipe_up": ("Daumen-Wisch hoch", "Daumen über den Zeigefinger nach oben"),
    "swipe_down": ("Daumen-Wisch runter", "Daumen über den Zeigefinger nach unten"),
    "index_tap": ("Zeigefinger tippen", "Daumen und Zeigefinger kurz zusammen"),
    "index_doubletap": ("Zeigefinger doppelt tippen", "Zweimal schnell Daumen + Zeigefinger"),
    "middle_tap": ("Mittelfinger tippen", "Daumen und Mittelfinger kurz zusammen"),
    "middle_doubletap": ("Mittelfinger doppelt tippen", "Zweimal schnell Daumen + Mittelfinger"),
    "middle_hold": ("Mittelfinger halten", "Daumen + Mittelfinger ca. 1 s halten"),
}
MOUSE_GESTURES = ["swipe_left", "swipe_right", "swipe_up", "swipe_down"]

# Built-in actions: name -> (German label, key combo or None for special handling).
ACTIONS: dict[str, tuple[str, str | None]] = {
    "none": ("Nichts", None),
    # Fenster & Desktop
    "desktop_prev": ("Vorheriger virtueller Desktop", "ctrl+win+left"),
    "desktop_next": ("Nächster virtueller Desktop", "ctrl+win+right"),
    "desktop_new": ("Neuer virtueller Desktop", "ctrl+win+d"),
    "desktop_close": ("Virtuellen Desktop schließen", "ctrl+win+f4"),
    "task_view": ("Aktive Anwendungen (Win+Tab)", "win+tab"),
    "show_desktop": ("Desktop anzeigen (Win+D)", "win+d"),
    "alt_tab": ("Zum letzten Fenster (Alt+Tab)", "alt+tab"),
    "close_window": ("Fenster schließen (Alt+F4)", "alt+f4"),
    "maximize": ("Fenster maximieren", "win+up"),
    "minimize": ("Fenster minimieren", "win+down"),
    "snap_left": ("Fenster links andocken", "win+left"),
    "snap_right": ("Fenster rechts andocken", "win+right"),
    "start_menu": ("Startmenü", "win"),
    "search": ("Windows-Suche", "win+s"),
    "explorer": ("Explorer öffnen", "win+e"),
    "settings": ("Windows-Einstellungen", "win+i"),
    "notifications": ("Benachrichtigungen", "win+n"),
    "screenshot": ("Bildschirmausschnitt (Win+Shift+S)", "win+shift+s"),
    "lock": ("PC sperren (Win+L)", "win+l"),
    "escape": ("Escape", "esc"),
    "enter": ("Enter", "enter"),
    # Bearbeiten
    "copy": ("Kopieren", "ctrl+c"),
    "paste": ("Einfügen", "ctrl+v"),
    "cut": ("Ausschneiden", "ctrl+x"),
    "undo": ("Rückgängig", "ctrl+z"),
    "redo": ("Wiederholen", "ctrl+y"),
    "select_all": ("Alles markieren", "ctrl+a"),
    "save": ("Speichern", "ctrl+s"),
    # Browser
    "back": ("Zurück (Alt+Links)", "alt+left"),
    "forward": ("Vorwärts (Alt+Rechts)", "alt+right"),
    "new_tab": ("Neuer Tab", "ctrl+t"),
    "close_tab": ("Tab schließen", "ctrl+w"),
    "next_tab": ("Nächster Tab", "ctrl+tab"),
    "prev_tab": ("Vorheriger Tab", "ctrl+shift+tab"),
    "reopen_tab": ("Geschlossenen Tab wiederherstellen", "ctrl+shift+t"),
    "refresh": ("Neu laden (F5)", "f5"),
    "zoom_in": ("Vergrößern (Strg +)", "ctrl+plus"),
    "zoom_out": ("Verkleinern (Strg -)", "ctrl+minus"),
    "fullscreen": ("Vollbild (F11)", "f11"),
    # Medien
    "play_pause": ("Wiedergabe / Pause", "media_play_pause"),
    "next_track": ("Nächster Titel", "media_next"),
    "prev_track": ("Vorheriger Titel", "media_prev"),
    "media_stop": ("Wiedergabe stoppen", "media_stop"),
    "mute": ("Ton aus / an", "volume_mute"),
    "volume_up": ("Lauter", "volume_up"),
    "volume_down": ("Leiser", "volume_down"),
    "mic_mute": ("Mikrofon stumm (Teams, Win+Alt+K)", "win+alt+k"),
    # Präsentation
    "slide_next": ("Nächste Folie", "right"),
    "slide_prev": ("Vorherige Folie", "left"),
    "slide_start": ("Präsentation von Anfang (F5)", "f5"),
    "slide_start_here": ("Präsentation ab aktueller Folie (Shift+F5)", "shift+f5"),
    "slide_end": ("Präsentation beenden (Esc)", "esc"),
    "slide_black": ("Bildschirm schwarz (B)", "b"),
    "slide_white": ("Bildschirm weiß (W)", "w"),
    "slide_laser": ("Laserpointer an / aus (Strg+L)", "ctrl+l"),
    # Maus
    "left_click": ("Linksklick", None),
    "right_click": ("Rechtsklick", None),
    "middle_click": ("Mittelklick", None),
    "double_click": ("Doppelklick", None),
    "scroll_up": ("Nach oben scrollen", None),
    "scroll_down": ("Nach unten scrollen", None),
    # BandControl
    "toggle_cursor": ("Maus-Modus an / aus", None),
    "next_profile": ("Nächstes Profil", None),
    "prev_profile": ("Vorheriges Profil", None),
}
# Also allowed as values: "keys:ctrl+shift+t" (any combo), "profile:<name>" and "cmd:<id>".

ACTION_GROUPS: list[tuple[str, list[str]]] = [
    ("Fenster & Desktop", ["desktop_prev", "desktop_next", "desktop_new", "desktop_close", "task_view",
                           "show_desktop", "alt_tab", "close_window", "maximize", "minimize", "snap_left",
                           "snap_right", "start_menu", "search", "explorer", "settings", "notifications",
                           "screenshot", "lock", "escape", "enter"]),
    ("Bearbeiten", ["copy", "paste", "cut", "undo", "redo", "select_all", "save"]),
    ("Browser", ["back", "forward", "new_tab", "close_tab", "next_tab", "prev_tab", "reopen_tab", "refresh",
                 "zoom_in", "zoom_out", "fullscreen"]),
    ("Medien & Ton", ["play_pause", "next_track", "prev_track", "media_stop", "mute", "volume_up", "volume_down",
                      "mic_mute"]),
    ("Präsentation", ["slide_next", "slide_prev", "slide_start", "slide_start_here", "slide_end", "slide_black",
                      "slide_white", "slide_laser"]),
    ("Maus", ["left_click", "right_click", "middle_click", "double_click", "scroll_up", "scroll_down"]),
    ("BandControl", ["toggle_cursor", "next_profile", "prev_profile"]),
]

DIAL_MODES: dict[str, str] = {"volume": "Lautstärke", "scroll": "Scrollen", "zoom": "Zoom", "none": "Aus"}

DEFAULTS: dict = {
    "version": 2,
    "hand": "auto",  # auto = what the band reports; or "left" / "right"
    "start_profile": "desktop",
    # These work in every profile (also in mouse mode, except middle_doubletap). "none" = use the profile's.
    "everywhere": {
        "middle_hold": "toggle_cursor",
        "middle_doubletap": "next_profile",
    },
    "profiles": {
        "desktop": {
            "label": "Desktop",
            "swipe_left": "desktop_prev",
            "swipe_right": "desktop_next",
            "swipe_up": "task_view",
            "swipe_down": "alt_tab",
            "index_tap": "none",
            "index_doubletap": "play_pause",
            "middle_tap": "none",
            "dial": "volume",  # index pinch + turn the wrist: volume / scroll / zoom / none
        },
        "praesentation": {
            "label": "Präsentation",
            "swipe_left": "slide_prev",
            "swipe_right": "slide_next",
            "swipe_up": "slide_start",
            "swipe_down": "slide_end",
            "index_tap": "slide_next",
            "index_doubletap": "slide_black",
            "middle_tap": "slide_prev",
            "dial": "none",
        },
    },
    # Mouse mode: forearm moves the pointer, index pinch = left click (hold = drag),
    # middle pinch = right click, middle hold = mouse mode off.
    "mouse_mode": {
        "swipe_up": "scroll_up",
        "swipe_down": "scroll_down",
        "swipe_left": "back",
        "swipe_right": "forward",
    },
    # Custom commands: id -> {"name": ..., "steps": [{"type": ..., "value": ..., "args": ...}]}
    "commands": {
        "rechner": {"name": "Rechner öffnen", "steps": [{"type": "run", "value": "calc.exe", "args": ""}]},
    },
    "cursor": {
        "speed": 45,  # pixels per degree of arm movement (at 100 % display scaling)
        "steadiness": 0.5,  # 0 = most responsive, 1 = steadiest
        "flick_boost": 1.6,  # how much a quick flick accelerates
        "scroll_notches": 3,
    },
    "dial": {"sensitivity": 1.0, "invert": False},
    "notifications": True,
    "start_minimized": False,
    "updates": {"auto_check": True, "repo": ""},
}

# Sections that replace the defaults as a whole (so deleted entries stay deleted).
_REPLACE = {"profiles", "commands"}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict) and key not in _REPLACE:
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def validate_action(value: str, data: dict | None = None) -> bool:
    if not isinstance(value, str):
        return False
    if value in ACTIONS:
        return True
    if value.startswith("keys:"):
        from .actions import parse_combo
        try:
            parse_combo(value[5:])
            return True
        except ValueError:
            return False
    if value.startswith("cmd:"):
        return data is None or value[4:] in data.get("commands", {})
    if value.startswith("profile:"):
        return data is None or value[8:] in data.get("profiles", {})
    return False


def new_id(name: str, existing) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
                  .replace("ß", "ss")).strip("_")[:24] or "eintrag"
    candidate = base
    while candidate in existing:
        candidate = f"{base}_{uuid.uuid4().hex[:4]}"
    return candidate


class Config:
    def __init__(self, path: Path | None = None, data: dict | None = None):
        self.path = path
        self.data = _merge(DEFAULTS, data or {})
        self.problems = self._check()

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or app_dir() / "config.json"
        if not path.exists():
            config = cls(path)
            config.save()
            log.info("Standard-Einstellungen angelegt: %s", path)
            return config
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            log.error("config.json ist fehlerhaft (%s) - nutze Standardwerte", error)
            backup = path.with_suffix(".defekt.json")
            try:
                path.replace(backup)
                log.error("Die fehlerhafte Datei liegt jetzt unter %s", backup)
            except OSError:
                pass
            data = {}
        config = cls(path, data)
        for problem in config.problems:
            log.warning("config.json: %s", problem)
        if data.get("version") != DEFAULTS["version"]:
            config.save()  # write the upgraded file (new sections, version 2)
        return config

    def save(self) -> None:
        if self.path is None:
            return
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, self.path)

    def _check(self) -> list[str]:
        problems = []
        self.data["version"] = DEFAULTS["version"]
        if not self.data["profiles"]:
            self.data["profiles"] = copy.deepcopy(DEFAULTS["profiles"])
            problems.append("keine Profile vorhanden - Standardprofile wiederhergestellt")
        commands = self.data["commands"]
        for cid, command in list(commands.items()):
            if not isinstance(command, dict) or not isinstance(command.get("steps"), list):
                problems.append(f"commands.{cid}: ungültiger Befehl (entfernt)")
                del commands[cid]
                continue
            command.setdefault("name", cid)
        sections = [("everywhere", self.data["everywhere"]), ("mouse_mode", self.data["mouse_mode"])]
        sections += [(f"profiles.{n}", p) for n, p in self.data["profiles"].items()]
        for name, section in sections:
            for key, value in list(section.items()):
                if key in ("label", "dial"):
                    continue
                if not validate_action(value, self.data):
                    problems.append(f"{name}.{key}: unbekannte Aktion '{value}' (wird ignoriert)")
                    section[key] = "none"
        for name, profile in self.data["profiles"].items():
            profile.setdefault("label", name)
            if profile.get("dial") not in DIAL_MODES:
                profile["dial"] = "none"
        if self.data["start_profile"] not in self.data["profiles"]:
            problems.append(f"start_profile '{self.data['start_profile']}' gibt es nicht")
            self.data["start_profile"] = next(iter(self.data["profiles"]))
        return problems

    @property
    def profiles(self) -> dict:
        return self.data["profiles"]

    @property
    def commands(self) -> dict:
        return self.data["commands"]

    def __getitem__(self, key):
        return self.data[key]

    def describe(self, action: str) -> str:
        return describe_action(action, self.data)


KEY_LABELS = {"ctrl": "Strg", "win": "Win", "alt": "Alt", "shift": "Shift", "left": "←", "right": "→", "up": "↑",
              "down": "↓", "esc": "Esc", "enter": "Enter", "space": "Leertaste", "tab": "Tab", "plus": "+",
              "minus": "-", "comma": ",", "period": ".", "delete": "Entf", "backspace": "Rücktaste",
              "pageup": "Bild ↑", "pagedown": "Bild ↓", "home": "Pos1", "end": "Ende", "insert": "Einfg",
              "printscreen": "Druck", "volume_up": "Lauter", "volume_down": "Leiser", "volume_mute": "Stumm",
              "media_play_pause": "Play/Pause", "media_next": "Nächster Titel", "media_prev": "Vorheriger Titel",
              "media_stop": "Stopp"}


def format_combo(combo: str) -> str:
    parts = [p for p in combo.lower().replace(" ", "").split("+") if p]
    return " + ".join(KEY_LABELS.get(p, p.upper() if len(p) <= 3 else p.capitalize()) for p in parts)


def describe_action(action: str, data: dict) -> str:
    if action in ACTIONS:
        return ACTIONS[action][0]
    if action.startswith("keys:"):
        return format_combo(action[5:])
    if action.startswith("cmd:"):
        command = data.get("commands", {}).get(action[4:])
        return f"Befehl: {command.get('name', action[4:])}" if command else "Befehl fehlt"
    if action.startswith("profile:"):
        profile = data.get("profiles", {}).get(action[8:])
        return f"Profil: {profile.get('label', action[8:])}" if profile else "Profil fehlt"
    return action


def effective_binding(data: dict, profile: str, cursor_on: bool, gesture: str) -> str:
    """Same rule as Controller._binding, computed from the edited data."""
    everywhere = data["everywhere"]
    if cursor_on:
        if gesture == "middle_hold":
            return everywhere.get("middle_hold", "none")
        return data["mouse_mode"].get(gesture, "none")
    if everywhere.get(gesture, "none") != "none":
        return everywhere[gesture]
    return data["profiles"].get(profile, {}).get(gesture, "none")
