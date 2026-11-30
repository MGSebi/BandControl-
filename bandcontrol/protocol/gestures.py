"""Gesture messages, the gesture router, and the pinch-and-turn dial.

Ports of Kinesis Gestures.swift and PinchDial.swift.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

FINGERS = ["unknown", "thumb", "index", "middle", "notApplicable"]
ACTIONS = ["unknown", "press", "release", "tap", "doubletap", "click", "up", "down", "left", "right", "wake",
           "swipeIn", "swipeOut", "ia", "partialPress", "partialRelease", "partialClick", "partialUp",
           "partialDown", "partialLeft", "partialRight"]
DERIVED = ["unknown", "singleTap", "doubleTap", "buttonHold", "buttonRelease", "buttonUp", "buttonDown",
           "buttonLeft", "buttonRight", "buttonPress", "buttonHoldRelease"]


def name_of(value: int, names: list[str]) -> str:
    return names[value] if value < len(names) else f"unrecognized:{value}"


@dataclass
class BandGesture:
    sequence: int
    timestamp_us: int
    finger: str
    action: str
    derived_action: str = "unknown"
    synthetic: bool = False
    received_at: float = 0.0

    @property
    def is_press(self) -> bool:
        return self.action == "press" or self.derived_action == "buttonPress"

    @property
    def is_release(self) -> bool:
        return self.action == "release" or self.derived_action in ("buttonRelease", "buttonHoldRelease")


# Recognized gestures, as plain strings so they can be used as config keys.
SWIPES = {"left": "swipe_left", "right": "swipe_right", "up": "swipe_up", "down": "swipe_down"}
TAPS = {
    ("index", "tap"): "index_tap",
    ("index", "doubletap"): "index_doubletap",
    ("middle", "tap"): "middle_tap",
    ("middle", "doubletap"): "middle_doubletap",
    # An index hold is the dial, so only the middle finger has a hold of its own.
    ("middle", "hold"): "middle_hold",
}
GESTURE_LABELS = {
    "swipe_left": "Daumen-Wisch links", "swipe_right": "Daumen-Wisch rechts",
    "swipe_up": "Daumen-Wisch hoch", "swipe_down": "Daumen-Wisch runter",
    "index_tap": "Zeigefinger tippen", "index_doubletap": "Zeigefinger doppelt tippen",
    "middle_tap": "Mittelfinger tippen", "middle_doubletap": "Mittelfinger doppelt tippen",
    "middle_hold": "Mittelfinger halten",
}


class GestureRouter:
    """Turns band gesture messages into recognized gestures, without duplicates."""

    def __init__(self):
        self._seen: list[str] = []
        self._last: dict[str, tuple[str, float]] = {}

    def reset(self) -> None:
        self._seen.clear()
        self._last.clear()

    def gesture(self, message: BandGesture, now: float) -> str | None:
        if message.synthetic or not (-0.1 <= now - message.received_at <= 0.35):
            return None
        derived_swipes = {"buttonLeft": "left", "buttonRight": "right", "buttonUp": "up", "buttonDown": "down"}
        if message.finger == "thumb" and (message.derived_action in derived_swipes or message.action in SWIPES):
            direction = derived_swipes.get(message.derived_action) or message.action
            gesture = SWIPES[direction]
            source = "derived" if message.derived_action in derived_swipes else "raw"
        else:
            actions = {"singleTap": "tap", "doubleTap": "doubletap", "buttonHold": "hold"}
            action = actions.get(message.derived_action, message.action)
            gesture = TAPS.get((message.finger, action))
            if gesture is None:
                return None
            source = "derived" if message.derived_action in actions else "raw"
        identity = f"{message.sequence}:{message.timestamp_us}:{message.finger}:{message.action}:{message.derived_action}"
        if identity in self._seen:
            return None
        self._seen.append(identity)
        if len(self._seen) > 128:
            self._seen.pop(0)
        last = self._last.get(gesture)
        if last and last[0] != source and abs(message.received_at - last[1]) < 0.18:
            return None
        self._last[gesture] = (source, message.received_at)
        return gesture


class ActionGate:
    """Only fresh gestures act, and not faster than once per `minimum_interval`."""

    def __init__(self, minimum_interval: float = 0.4):
        self.armed_at = math.inf
        self.last_action = -math.inf
        self.minimum_interval = minimum_interval

    def arm(self, time: float) -> None:
        self.armed_at = time
        self.last_action = -math.inf

    def pause(self) -> None:
        self.armed_at = math.inf

    def allows(self, event_time: float, now: float) -> bool:
        if not (event_time >= self.armed_at and -0.1 <= now - event_time <= 0.35
                and now - self.last_action >= self.minimum_interval):
            return False
        self.last_action = now
        return True


class PinchDial:
    """Index pinch held + wrist turn = relative rotation, from the gyro stream."""

    ARM_DELAY = 0.18

    def __init__(self):
        self.engaged = False
        self._pressed_at: dict[str, float] = {}
        self._index_can_arm = False
        self._last_gyro_at: float | None = None
        self._last_device_time: int | None = None
        self._bias = [0.0, 0.0, 0.0]
        self._integral = [0.0, 0.0, 0.0]
        self._axis: int | None = None

    def tick(self, now: float) -> None:
        if self._last_gyro_at is not None and now - self._last_gyro_at >= 0.35:
            self._pressed_at.clear()
            self._release()
        for finger, time in list(self._pressed_at.items()):
            if now - time >= 10:
                del self._pressed_at[finger]
                if finger == "index":
                    self._release()
        pressed = self._pressed_at.get("index")
        if (not self.engaged and self._index_can_arm and pressed is not None and now - pressed >= self.ARM_DELAY
                and self._last_gyro_at is not None and now - self._last_gyro_at < 0.35):
            self._release()
            self.engaged = True

    def gesture(self, gesture: BandGesture, now: float) -> None:
        self.tick(now)
        if gesture.synthetic or gesture.finger not in ("index", "middle"):
            return
        finger = gesture.finger
        if gesture.is_press and finger not in self._pressed_at:
            self._pressed_at[finger] = now
            if finger == "index":
                self._index_can_arm = self._last_gyro_at is not None and now - self._last_gyro_at < 0.35
        if gesture.is_release:
            self._pressed_at.pop(finger, None)
            if finger == "index":
                self._index_can_arm = False
                self._release()

    def gyro(self, timestamp: int, values: tuple[float, float, float], now: float) -> float | None:
        self.tick(now)
        previous = self._last_device_time
        self._last_device_time = timestamp
        self._last_gyro_at = now
        if previous is None or not (timestamp > previous and timestamp - previous <= 50_000):
            if self.engaged:
                self._pressed_at.pop("index", None)
                self._release()
            return None
        dt = (timestamp - previous) / 1e6
        if not self._pressed_at and all(abs(values[i] - self._bias[i]) < 45 for i in range(3)):
            k = 1 - math.exp(-dt / 2)
            self._bias = [self._bias[i] + (values[i] - self._bias[i]) * k for i in range(3)]
        # Observed 0.07 gyro scale; this remains a relative, experimental estimate.
        delta = [(values[i] - self._bias[i]) * (0.07 * dt) for i in range(3)]
        if not self.engaged:
            return None
        self._integral = [self._integral[i] + delta[i] for i in range(3)]
        if self._axis is None:
            dominant = max(range(3), key=lambda i: abs(self._integral[i]))
            if abs(self._integral[dominant]) >= 0.25:
                self._axis = dominant
                return self._integral[dominant]
        return delta[self._axis] if self._axis is not None else None

    def _release(self) -> None:
        self.engaged = False
        self._integral = [0.0, 0.0, 0.0]
        self._axis = None


class DialRouter:
    """Turns dial rotation into at most one key step every 80 ms."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self._remainder = 0.0
        self._last_dispatch = -math.inf
        self._last_input = -math.inf

    def turn(self, delta: float, sensitivity: float, now: float) -> int:
        if not (math.isfinite(delta) and math.isfinite(sensitivity) and 0.5 <= sensitivity <= 4):
            return 0
        if now - self._last_input > 0.35:
            self.reset()
        self._last_input = now
        if self._remainder * delta < 0:
            self._remainder = 0.0
        # One step per two degrees in the relative gyro estimate at 1x.
        self._remainder = min(2.0, max(-2.0, self._remainder + delta * sensitivity * 0.5))
        if now - self._last_dispatch < 0.08:
            return 0
        steps = max(-1, min(1, int(self._remainder)))
        if steps == 0:
            return 0
        self._remainder = math.fmod(self._remainder, 1.0)
        self._last_dispatch = now
        return steps
