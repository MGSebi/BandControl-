"""Turns band events into PC actions: profiles, gesture bindings, dial and mouse mode."""

from __future__ import annotations

import logging
import math
import time
from typing import Callable

from .actions import Actions
from .commands import CommandRunner
from .config import ACTIONS, Config
from .protocol.gestures import GESTURE_LABELS, ActionGate, BandGesture, DialRouter, GestureRouter
from .protocol.pointer import STANDARD_SPEED, AirPointer, ForearmAim, PointerHome, PointerPacer, PointerReach
from .protocol.session import Event

log = logging.getLogger("bandcontrol.controller")


class Controller:
    def __init__(self, config: Config, actions: Actions, clock: Callable[[], float] = time.monotonic,
                 notify: Callable[[str, str], None] = lambda title, text: None,
                 runner: CommandRunner | None = None):
        self.config = config
        self.actions = actions
        self.runner = runner or CommandRunner(actions)
        self.clock = clock
        self.notify = notify
        self.profile = config["start_profile"]
        self.connected = False
        self.paused = False
        self.cursor_on = False
        self.battery: int | None = None
        self.charging: bool | None = None
        self.band_hand: str | None = None
        self.last_action = ""
        self.last_gesture = ""
        self.status_text = "Nicht verbunden"
        self.on_change: Callable[[], None] = lambda: None
        self.on_gesture: Callable[[str], None] = lambda gesture: None
        self._router = GestureRouter()
        self._gate = ActionGate()
        self._dial = DialRouter()
        self._dial_engaged = False
        self._cursor_setup()

    # -- state ---------------------------------------------------------------

    @property
    def hand(self) -> str:
        configured = self.config["hand"]
        if configured in ("left", "right"):
            return configured
        return self.band_hand or "right"

    @property
    def profile_label(self) -> str:
        return self.config.profiles[self.profile].get("label", self.profile)

    def _cursor_setup(self) -> None:
        c = self.config["cursor"]
        self._pointer = AirPointer(steadiness=float(c["steadiness"]), fast_factor=float(c["flick_boost"]))
        self._pacer = PointerPacer()
        self._home = PointerHome()
        self._reach = PointerReach.standard(self.hand)
        self._last_orientation = -math.inf
        self._needs_anchor = True
        self._held: str | None = None  # finger holding the left button
        self._pressed: set[str] = set()
        self._middle_hold_seen = False
        self._last_posted: tuple[int, int] | None = None

    def _changed(self) -> None:
        try:
            self.on_change()
        except Exception:  # never let the UI break input handling
            log.exception("Status-Update fehlgeschlagen")

    def set_status(self, text: str) -> None:
        self.status_text = text
        self._changed()

    def set_connected(self, connected: bool) -> None:
        self.connected = connected
        if connected:
            self._router.reset()
            self._gate.arm(self.clock())
            self._dial.reset()
            if self.paused:
                self._gate.pause()
        else:
            self._release_buttons()
            if self.cursor_on:
                self.set_cursor(False, announce=False)
        self._changed()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            self._gate.pause()
            self._release_buttons()
            if self.cursor_on:
                self.set_cursor(False, announce=False)
        else:
            self._gate.arm(self.clock())
        self.notify("BandControl", "Pausiert" if paused else "Steuerung aktiv")
        self._changed()

    def set_profile(self, name: str) -> None:
        if name not in self.config.profiles:
            return
        self.profile = name
        self._dial.reset()
        self.notify("Profil", self.profile_label)
        log.info("Profil: %s", self.profile_label)
        self._changed()

    def next_profile(self, step: int = 1) -> None:
        names = list(self.config.profiles)
        index = names.index(self.profile) if self.profile in names else 0
        self.set_profile(names[(index + step) % len(names)])

    def set_config(self, config: Config) -> None:
        self.config = config
        if self.profile not in config.profiles:
            self.set_profile(config["start_profile"])
        self._reach = PointerReach.standard(self.hand)
        c = config["cursor"]
        self._pointer = AirPointer(steadiness=float(c["steadiness"]), fast_factor=float(c["flick_boost"]))
        self._needs_anchor = True
        self._changed()

    def set_cursor(self, on: bool, announce: bool = True) -> None:
        if on and (self.paused or not self.connected):
            return
        self._release_buttons()
        self._cursor_setup()
        self.cursor_on = on
        if announce:
            self.notify("Maus-Modus", "An - Unterarm bewegen, Zeigefinger = Klick" if on else "Aus")
        log.info("Maus-Modus %s", "an" if on else "aus")
        self._changed()

    # -- events --------------------------------------------------------------

    def handle(self, event: Event) -> None:
        kind = event.kind
        if kind == "connected":
            self.set_connected(True)
        elif kind == "gesture":
            self._gesture(event.value)
        elif kind == "dial_state":
            self._dial_engaged = bool(event.value)
            self._dial.reset()
        elif kind == "dial_turn":
            self._dial_turn(float(event.value), event.at)
        elif kind == "orientation" and self.cursor_on:
            aim = ForearmAim.from_quaternion(event.value[1], ForearmAim.forearm_axis(self.hand))
            if aim is not None:
                self._last_orientation = event.at
                if not self._pointer.receive(aim, event.at):
                    self._needs_anchor = True
        elif kind == "gyro" and self.cursor_on:
            self._pointer.receive_gyro(event.value[1], event.at)
        elif kind == "battery_status" and event.value is not None:
            self.battery, self.charging = event.value.level, event.value.charging
            self._changed()
        elif kind == "battery":
            self.battery = event.value
            self._changed()
        elif kind == "handedness":
            self.band_hand = event.value
            self._reach = PointerReach.standard(self.hand)
            self._changed()

    def _binding(self, gesture: str) -> str:
        everywhere = self.config["everywhere"]
        if self.cursor_on:
            if gesture == "middle_hold":
                return everywhere.get("middle_hold", "none")
            return self.config["mouse_mode"].get(gesture, "none")
        if gesture in everywhere and everywhere[gesture] != "none":
            return everywhere[gesture]
        return self.config.profiles[self.profile].get(gesture, "none")

    def _gesture(self, message: BandGesture) -> None:
        now = self.clock()
        if self.cursor_on:
            self._cursor_gesture(message, now)
        recognized = self._router.gesture(message, now)
        if recognized is None:
            return
        self.last_gesture = recognized
        try:
            self.on_gesture(recognized)
        except Exception:
            log.exception("Gesten-Anzeige fehlgeschlagen")
        action = self._binding(recognized)
        if self.cursor_on and recognized == "middle_hold":
            self._middle_hold_seen = True
        if action == "none":
            return
        # Mode switches are not rate limited against each other the same way as shortcuts.
        if not self._gate.allows(message.received_at, now):
            return
        self.perform(action, GESTURE_LABELS.get(recognized, recognized))

    def perform(self, action: str, source: str = "") -> None:
        try:
            if action == "toggle_cursor":
                self.set_cursor(not self.cursor_on)
            elif action == "next_profile":
                self.next_profile()
            elif action == "prev_profile":
                self.next_profile(-1)
            elif action.startswith("profile:"):
                self.set_profile(action[8:])
            elif action in ("scroll_up", "scroll_down"):
                notches = int(self.config["cursor"]["scroll_notches"])
                self.actions.scroll(notches if action == "scroll_up" else -notches)
            elif action in ("left_click", "right_click", "middle_click"):
                button = action.split("_")[0]
                self.actions.mouse_button(button, True)
                self.actions.mouse_button(button, False)
            elif action == "double_click":
                for _ in range(2):
                    self.actions.mouse_button("left", True)
                    self.actions.mouse_button("left", False)
            elif action.startswith("keys:"):
                self.actions.keys(action[5:])
            elif action.startswith("cmd:"):
                command = self.config.commands.get(action[4:])
                if command is None:
                    log.warning("Befehl %s gibt es nicht mehr", action[4:])
                    return
                if not self.runner.run(action[4:], command):
                    log.info("Befehl '%s' läuft noch", command.get("name"))
                    return
            elif action in ACTIONS and ACTIONS[action][1]:
                self.actions.keys(ACTIONS[action][1])
            else:
                log.warning("Unbekannte Aktion: %s", action)
                return
        except Exception:
            log.exception("Aktion %s fehlgeschlagen", action)
            return
        label = self.config.describe(action)
        self.last_action = f"{source} → {label}" if source else label
        log.info("%s", self.last_action)
        self._changed()

    def _dial_turn(self, delta: float, at: float) -> None:
        if self.cursor_on or self.paused or not self.connected:
            return
        mode = self.config.profiles[self.profile].get("dial", "none")
        if mode not in ("volume", "scroll", "zoom"):
            return
        now = self.clock()
        if now - at > 0.35:
            return
        if self.hand == "left":
            delta = -delta
        if self.config["dial"].get("invert"):
            delta = -delta
        steps = self._dial.turn(delta, float(self.config["dial"]["sensitivity"]), now)
        if not steps:
            return
        if mode == "volume":
            self.actions.keys("volume_up" if steps > 0 else "volume_down")
        elif mode == "scroll":
            self.actions.scroll(1 if steps > 0 else -1)
        else:
            self.actions.keys("ctrl+plus" if steps > 0 else "ctrl+minus")

    # -- mouse mode ------------------------------------------------------------

    def _release_buttons(self) -> None:
        if getattr(self, "_held", None):
            self._held = None
            try:
                self.actions.mouse_button("left", False)
            except Exception:
                log.exception("Maustaste loslassen fehlgeschlagen")

    def _guard_click(self, at: float) -> None:
        if self._pointer.approach != "tracking":
            self._pointer.guard_click(at)
            self._pacer.clear()

    def _cursor_gesture(self, message: BandGesture, now: float) -> None:
        if message.synthetic or message.finger not in ("index", "middle") or now - message.received_at > 0.35:
            return
        finger = message.finger
        if message.is_release:
            if finger in self._pressed:
                self._pressed.discard(finger)
                self._guard_click(message.received_at)
                if finger == "index" and self._held == "index":
                    self._held = None
                    self.actions.mouse_button("left", False)
                elif finger == "middle":
                    if not self._middle_hold_seen:
                        # Right click on release, so a middle hold can turn mouse mode off instead.
                        self.actions.mouse_button("right", True)
                        self.actions.mouse_button("right", False)
                        self.last_action = "Rechtsklick"
                        self._changed()
                    self._middle_hold_seen = False
            return
        if not message.is_press or message.derived_action == "buttonHold" or finger in self._pressed:
            return
        self._pressed.add(finger)
        self._guard_click(message.received_at)
        if finger == "index":
            self._release_buttons()
            self.actions.mouse_button("left", True)
            self._held = "index"
            self.last_action = "Linksklick"
            self._changed()
        else:
            self._middle_hold_seen = False

    def frame(self) -> None:
        """Post this frame's share of pointer movement. Call at display rate (~8-16 ms)."""
        now = self.clock()
        if not self.cursor_on or now - self._last_orientation > 0.15:
            self._pacer.clear()
            return
        movement = self._pointer.timed_movement()
        if movement is None:
            return
        if self._needs_anchor:
            self._needs_anchor = False
            self._pacer.clear()
            return
        location = self.actions.cursor_position()
        if location is None:
            return
        scale = float(self.config["cursor"]["speed"] or STANDARD_SPEED) * self.actions.pixels_per_point()
        if self._last_posted and math.hypot(location[0] - self._last_posted[0], location[1] - self._last_posted[1]) > 2:
            self._home.reset()  # the real mouse moved the pointer: that's home now
        pointer = (location[0] / scale, location[1] / scale)
        aim = self._pointer.aim
        arm = self._reach.screen_degrees((aim.azimuth, aim.elevation)) if aim else None
        for at, step in movement:
            degrees = self._reach.screen_degrees(step)
            if arm is not None:
                degrees = self._home.adjust(degrees, pointer, arm)
            self._pacer.add((degrees[0] * scale, degrees[1] * scale), at)
        delta = self._pacer.take(now)
        if delta is None:
            return
        target = (location[0] + delta[0], location[1] + delta[1])
        posted = self.actions.move_cursor(*target)
        self._last_posted = posted
        if arm is not None:
            posted_degrees = (posted[0] / scale, posted[1] / scale)
            if abs(posted[0] - target[0]) > 0.5:
                self._home.rehome(0, posted_degrees, arm)
            if abs(posted[1] - target[1]) > 0.5:
                self._home.rehome(1, posted_degrees, arm)
