"""Custom commands: a named list of steps (keys, text, programs, websites, shell commands, waits, clicks).

Commands run on their own thread so a "wait" step never blocks gesture handling.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
import webbrowser

from .actions import Actions, parse_combo

log = logging.getLogger("bandcontrol.commands")

# type -> (label, placeholder for the value field)
STEP_TYPES: dict[str, tuple[str, str]] = {
    "keys": ("Tastenkombination", "z. B. ctrl+shift+t"),
    "text": ("Text tippen", "Text, der eingegeben wird"),
    "run": ("Programm / Datei öffnen", "z. B. notepad.exe oder C:\\Pfad\\Datei.pdf"),
    "url": ("Webseite öffnen", "https://..."),
    "shell": ("Konsolenbefehl", "z. B. shutdown /a"),
    "wait": ("Warten (Millisekunden)", "z. B. 300"),
    "click": ("Mausklick", "left, right, middle oder double"),
}
CLICKS = {"left": "Links", "right": "Rechts", "middle": "Mitte", "double": "Doppelklick"}


def check_step(step: dict) -> str | None:
    """Return a German problem description, or None if the step is fine."""
    kind, value = step.get("type"), str(step.get("value", "")).strip()
    if kind not in STEP_TYPES:
        return f"Unbekannter Schritt '{kind}'"
    if kind == "keys":
        try:
            parse_combo(value)
        except ValueError as error:
            return str(error)
    elif kind == "wait":
        try:
            if not 0 <= int(value) <= 60000:
                raise ValueError
        except ValueError:
            return "Wartezeit muss zwischen 0 und 60000 ms liegen"
    elif kind == "click":
        if value not in CLICKS:
            return "Klick muss left, right, middle oder double sein"
    elif kind != "text" and not value:
        return "Bitte einen Wert eintragen"
    return None


def describe_step(step: dict) -> str:
    from .config import format_combo
    kind, value = step.get("type"), str(step.get("value", ""))
    if kind == "keys":
        return format_combo(value)
    if kind == "wait":
        return f"{value} ms warten"
    if kind == "click":
        return CLICKS.get(value, value)
    return value


class CommandRunner:
    def __init__(self, actions: Actions, launch=None, shell=None, open_url=None):
        self.actions = actions
        self._launch = launch or _launch
        self._shell = shell or _shell
        self._open_url = open_url or webbrowser.open
        self._running: set[str] = set()
        self._lock = threading.Lock()

    def run(self, cid: str, command: dict, wait: bool = False) -> bool:
        """Start a command. Returns False if the same command is still running."""
        with self._lock:
            if cid in self._running:
                return False
            self._running.add(cid)
        thread = threading.Thread(target=self._run, args=(cid, command), name=f"cmd-{cid}", daemon=True)
        thread.start()
        if wait:
            thread.join()
        return True

    def _run(self, cid: str, command: dict) -> None:
        try:
            for step in command.get("steps", []):
                problem = check_step(step)
                if problem:
                    log.warning("Befehl '%s': Schritt übersprungen (%s)", command.get("name", cid), problem)
                    continue
                self.step(step)
        except Exception:
            log.exception("Befehl '%s' fehlgeschlagen", command.get("name", cid))
        finally:
            with self._lock:
                self._running.discard(cid)

    def step(self, step: dict) -> None:
        kind, value = step["type"], str(step.get("value", "")).strip()
        if kind == "keys":
            self.actions.keys(value)
        elif kind == "text":
            self.actions.type_text(str(step.get("value", "")))
        elif kind == "run":
            self._launch(value, str(step.get("args", "")).strip())
        elif kind == "url":
            self._open_url(value if "://" in value else "https://" + value)
        elif kind == "shell":
            self._shell(value)
        elif kind == "wait":
            time.sleep(int(value) / 1000)
        elif kind == "click":
            if value == "double":
                for _ in range(2):
                    self.actions.mouse_button("left", True)
                    self.actions.mouse_button("left", False)
            else:
                self.actions.mouse_button(value, True)
                self.actions.mouse_button(value, False)


def _launch(target: str, args: str) -> None:
    target = os.path.expandvars(target.strip('"'))
    if hasattr(os, "startfile"):
        if args:
            os.startfile(target, arguments=args)  # type: ignore[attr-defined]
        else:
            os.startfile(target)  # type: ignore[attr-defined]
    else:
        subprocess.Popen([target] + (args.split() if args else []))


def _shell(command: str) -> None:
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    subprocess.Popen(command, shell=True, creationflags=flags, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
