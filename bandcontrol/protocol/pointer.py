"""Air cursor: forearm aim from the band's orientation, smoothing and acceleration.

Port of Kinesis AirCursor.swift (measurements and tuning notes are Kinesis').
Angles are in degrees. Aim: azimuth positive = left, elevation positive = up.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


def _rotate(q: tuple[float, float, float, float], v: tuple[float, float, float]) -> tuple[float, float, float]:
    """Rotate vector v by unit quaternion q = (w, x, y, z)."""
    w, x, y, z = q
    vx, vy, vz = v
    # t = 2 * cross(q.xyz, v)
    tx = 2 * (y * vz - z * vy)
    ty = 2 * (z * vx - x * vz)
    tz = 2 * (x * vy - y * vx)
    # v' = v + w * t + cross(q.xyz, t)
    return (vx + w * tx + (y * tz - z * ty),
            vy + w * ty + (z * tx - x * tz),
            vz + w * tz + (x * ty - y * tx))


@dataclass
class ForearmAim:
    azimuth: float
    elevation: float

    @staticmethod
    def forearm_axis(hand: str) -> tuple[float, float, float]:
        # Right wrist: body +y points at the hand. Left wrist (hand set to left): at the elbow.
        return (0.0, -1.0, 0.0) if hand == "left" else (0.0, 1.0, 0.0)

    @classmethod
    def from_quaternion(cls, values, axis=(0.0, 1.0, 0.0)) -> "ForearmAim | None":
        if not all(math.isfinite(v) for v in values):
            return None
        n2 = sum(v * v for v in values)
        if not 0.9 <= n2 <= 1.1:
            return None
        n = math.sqrt(n2)
        q = tuple(v / n for v in values)
        f = _rotate(q, axis)
        length = math.sqrt(sum(c * c for c in f)) or 1.0
        fx, fy, fz = (c / length for c in f)
        return cls(math.degrees(math.atan2(fy, fx)), math.degrees(math.asin(max(-1.0, min(1.0, fz)))))


class OneEuroFilter:
    """The 1-euro filter (Casiez, Roussel and Vogel, 2012)."""

    def __init__(self, minimum_cutoff: float, beta: float, derivative_cutoff: float = 1.0):
        self.minimum_cutoff = minimum_cutoff
        self.beta = beta
        self.derivative_cutoff = derivative_cutoff
        self._value: float | None = None
        self._derivative = 0.0

    @staticmethod
    def _smoothing(cutoff: float, dt: float) -> float:
        tau = 1 / (2 * math.pi * cutoff)
        return 1 / (1 + tau / dt)

    def filter(self, raw: float, dt: float) -> float:
        if self._value is None or dt <= 0:
            self._value = raw
            self._derivative = 0.0
            return raw
        previous = self._value
        self._derivative += ((raw - previous) / dt - self._derivative) * self._smoothing(self.derivative_cutoff, dt)
        cutoff = self.minimum_cutoff + self.beta * abs(self._derivative)
        self._value = previous + (raw - previous) * self._smoothing(cutoff, dt)
        return self._value

    def reset(self) -> None:
        self._value = None
        self._derivative = 0.0


def _smoothstep(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


class PointerAcceleration:
    SLOW_SPEED = 2.0
    FAST_SPEED = 30.0
    SLOW_FACTOR = 0.6
    FAST_FACTOR = 1.6

    @classmethod
    def factor(cls, speed: float, fast: float = FAST_FACTOR) -> float:
        if not math.isfinite(speed):
            return cls.SLOW_FACTOR
        eased = _smoothstep((speed - cls.SLOW_SPEED) / (cls.FAST_SPEED - cls.SLOW_SPEED))
        return cls.SLOW_FACTOR + (fast - cls.SLOW_FACTOR) * eased


def _remainder(x: float, y: float) -> float:
    return math.remainder(x, y)


class AirPointer:
    """Moves the pointer by how the forearm's aim changes, like a mouse."""

    STEEP_ELEVATION = 75.0
    MAXIMUM_GAP = 0.5
    GYRO_SCALE = 0.07
    CLICK_GUARD = (3.5, 6.0)
    CLICK_GUARD_SECONDS = 0.4

    def __init__(self, steadiness: float = 0.5, fast_factor: float = PointerAcceleration.FAST_FACTOR):
        self.steadiness = steadiness
        self.fast_factor = fast_factor
        self.acceleration_seconds = 0.03
        self._az = OneEuroFilter(1.2, 0.12)
        self._el = OneEuroFilter(1.2, 0.12)
        self._unwrapped_azimuth: float | None = None
        self._last_raw_azimuth = 0.0
        self._last_raw_elevation = 0.0
        self._last_time: float | None = None
        self.aim: ForearmAim | None = None
        self._pending: list[tuple[float, tuple[float, float]]] = []
        self._gate_speed = 0.0
        self._gyro_bias = [0.0, 0.0, 0.0]
        self._last_gyro_time: float | None = None
        self.speed = 0.0
        self._recent: list[tuple[float, float]] = []
        self._acceleration_speed = 0.0
        self._click_guard_until = -math.inf
        self._click_guard_speed = 0.0

    def still(self, time: float | None = None) -> tuple[float, float]:
        low = 0.5 + 0.7 * max(0.0, min(1.0, self.steadiness))
        base = (low, low + 0.5)
        if time is None:
            return base
        strength = max(0.0, min(1.0, (self._click_guard_until - time) / self.CLICK_GUARD_SECONDS))
        if strength <= 0:
            return base
        guard_low = max(self.CLICK_GUARD[0], self._click_guard_speed)
        guard_high = guard_low + (self.CLICK_GUARD[1] - self.CLICK_GUARD[0])
        lo = base[0] + (guard_low - base[0]) * strength
        hi = base[1] + (guard_high - base[1]) * strength
        return lo, max(hi, lo + 0.1)

    @property
    def approach(self) -> str:
        if self.speed < 3:
            return "still"
        peak = max([s for _, s in self._recent], default=self.speed)
        return "settling" if self.speed < 15 and self.speed < peak * 0.8 else "tracking"

    def guard_click(self, time: float) -> None:
        self._click_guard_until = time + self.CLICK_GUARD_SECONDS
        self._click_guard_speed = self.speed
        if self._unwrapped_azimuth is None:
            return
        self._az.reset()
        self._el.reset()
        self.aim = ForearmAim(self._az.filter(self._unwrapped_azimuth, 0), self._el.filter(self._last_raw_elevation, 0))
        self._pending = []

    def motion(self, time: float) -> float:
        lo, hi = self.still(time)
        judged = self.speed if time < self._click_guard_until else self._gate_speed
        return _smoothstep((judged - lo) / (hi - lo))

    def receive_gyro(self, raw: tuple[float, float, float], time: float) -> None:
        if not all(math.isfinite(v) for v in raw):
            return
        dt = time - self._last_gyro_time if self._last_gyro_time is not None else 0.0
        self._last_gyro_time = time
        if not 0 < dt < self.MAXIMUM_GAP:
            return
        corrected = [raw[i] * self.GYRO_SCALE - self._gyro_bias[i] for i in range(3)]
        if math.sqrt(sum(c * c for c in corrected)) < 0.8:
            k = 1 - math.exp(-dt / 4)
            self._gyro_bias = [self._gyro_bias[i] + corrected[i] * k for i in range(3)]
        # Body +y is the forearm, so rotation around y is a twist, which never moves the pointer.
        rate = math.sqrt(corrected[0] ** 2 + corrected[2] ** 2)
        self.speed += (rate - self.speed) * (1 - math.exp(-dt / 0.1))
        self._acceleration_speed += (rate - self._acceleration_speed) * (1 - math.exp(-dt / self.acceleration_seconds))
        self._gate_speed = max(self.speed, self._gate_speed * math.exp(-dt / 0.15))
        self._recent.append((time, self.speed))
        self._recent = [r for r in self._recent if time - r[0] <= 0.2]

    def receive(self, sample: ForearmAim, time: float) -> bool:
        gap = time - self._last_time if self._last_time is not None else math.inf
        if gap <= 0:
            return True
        self._last_time = time
        if gap > self.MAXIMUM_GAP or self._unwrapped_azimuth is None:
            self._az.reset()
            self._el.reset()
            self._unwrapped_azimuth = sample.azimuth
            self._last_raw_azimuth = sample.azimuth
            self._last_raw_elevation = sample.elevation
            self.aim = ForearmAim(self._az.filter(sample.azimuth, 0), self._el.filter(sample.elevation, 0))
            self._pending = []
            return False
        if abs(sample.elevation) < self.STEEP_ELEVATION:
            self._unwrapped_azimuth += _remainder(sample.azimuth - self._last_raw_azimuth, 360)
        self._last_raw_azimuth = sample.azimuth
        self._last_raw_elevation = sample.elevation
        nxt = ForearmAim(self._az.filter(self._unwrapped_azimuth, gap), self._el.filter(sample.elevation, gap))
        if self.aim is not None:
            gain = self.motion(time) * PointerAcceleration.factor(self._acceleration_speed, self.fast_factor)
            step = ((nxt.azimuth - self.aim.azimuth) * gain, (nxt.elevation - self.aim.elevation) * gain)
            if step != (0.0, 0.0):
                self._pending.append((time, step))
        self.aim = nxt
        return True

    def timed_movement(self) -> list[tuple[float, tuple[float, float]]] | None:
        if self.aim is None:
            return None
        pending, self._pending = self._pending, []
        return pending

    def discard(self) -> None:
        self._pending = []


class PointerPacer:
    """Plays movement back smoothly a fixed moment behind the arm (band data comes in batches)."""

    PLAYBACK_SECONDS = 0.03

    def __init__(self, seconds: float = PLAYBACK_SECONDS):
        self.seconds = seconds
        self._steps: list[list] = []  # [start, end, (x, y)]
        self._taken_until = -math.inf

    def add(self, points: tuple[float, float], time: float) -> None:
        previous = self._steps[-1][1] if self._steps else self._taken_until
        end = max(time, previous)
        self._steps.append([max(previous, end - 1.0 / 64), end, list(points)])

    def take(self, now: float) -> tuple[float, float] | None:
        until = now - self.seconds if self.seconds > 0 else math.inf
        tx = ty = 0.0
        while self._steps:
            first = self._steps[0]
            if first[1] <= until:
                tx += first[2][0]
                ty += first[2][1]
                self._steps.pop(0)
                self._taken_until = max(self._taken_until, first[1])
                continue
            start = max(first[0], self._taken_until)
            if until > start:
                part = (until - start) / (first[1] - start)
                px, py = first[2][0] * part, first[2][1] * part
                tx += px
                ty += py
                first[2][0] -= px
                first[2][1] -= py
                self._taken_until = until
            break
        if abs(tx) + abs(ty) < 0.05:
            if (tx or ty) and self._steps:
                self._steps[0][2][0] += tx
                self._steps[0][2][1] += ty
            return None
        return tx, ty

    def clear(self) -> None:
        self._steps = []


class PointerHome:
    """Keeps pointer and arm from drifting apart (see Kinesis notes)."""

    STRENGTH = 0.25
    FULL_DEGREES = 12.0

    def __init__(self):
        self._home: list[float] | None = None

    def reset(self) -> None:
        self._home = None

    def rehome(self, axis: int, pointer, arm) -> None:
        if self._home is not None:
            self._home[axis] = pointer[axis] - arm[axis]

    def adjust(self, step, pointer, arm, strength: float = STRENGTH):
        offset = (pointer[0] - arm[0], pointer[1] - arm[1])
        if self._home is None:
            self._home = list(offset)
            return step
        off = (offset[0] - self._home[0], offset[1] - self._home[1])
        adjusted = list(step)
        for axis in (0, 1):
            if step[axis] != 0 and off[axis] != 0:
                amount = strength * min(1.0, abs(off[axis]) / self.FULL_DEGREES)
                adjusted[axis] *= (1 + amount) if step[axis] * off[axis] < 0 else (1 - amount)
        return tuple(adjusted)


@dataclass
class PointerReach:
    degrees_across_width: float = 75.0
    degrees_across_height: float = 34.0
    up_tilt: float = 0.0
    across_tilt: float = 0.0

    @classmethod
    def standard(cls, hand: str) -> "PointerReach":
        return cls(75.0, 34.0, 0.1 if hand != "left" else 0.0, 0.0)

    def screen_degrees(self, aim) -> tuple[float, float]:
        """Aim change (azimuth +left, elevation +up) -> screen degrees (+right, +down)."""
        scale = 1 + self.up_tilt * self.across_tilt
        right = -(aim[0] - self.up_tilt * aim[1]) / scale
        up = (self.across_tilt * aim[0] + aim[1]) / scale
        return right, -up


STANDARD_SPEED = 45.0  # points per degree of arm turn (Kinesis' best-scoring setting)
