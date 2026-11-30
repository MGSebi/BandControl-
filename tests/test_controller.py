import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bandcontrol.actions import RecordingActions, parse_combo  # noqa: E402
from bandcontrol.config import DEFAULTS, Config  # noqa: E402
from bandcontrol.controller import Controller  # noqa: E402
from bandcontrol.protocol.gestures import BandGesture  # noqa: E402
from bandcontrol.protocol.session import Event  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def setup(**config):
    clock = Clock()
    actions = RecordingActions()
    controller = Controller(Config(None, config), actions, clock=clock)
    controller.set_connected(True)
    clock.t += 1
    return controller, actions, clock


seq = [0]


def gesture(controller, clock, finger, action="unknown", derived="unknown"):
    seq[0] += 1
    g = BandGesture(seq[0], seq[0] * 1000, finger, action, derived, False, clock.t)
    controller.handle(Event("gesture", g, clock.t))


def keys(actions):
    return [c[1] for c in actions.calls if c[0] == "keys"]


def test_default_config_is_valid():
    assert Config(None, {}).problems == []
    assert parse_combo("ctrl+win+left") == [0x11, 0x5B, 0x25]


def test_desktop_profile_swipes():
    c, a, clock = setup()
    gesture(c, clock, "thumb", "right", "buttonRight")
    clock.t += 0.5
    gesture(c, clock, "thumb", "up")
    assert keys(a) == ["ctrl+win+right", "win+tab"]


def test_rate_limit_and_stale_gestures():
    c, a, clock = setup()
    gesture(c, clock, "thumb", "left")
    clock.t += 0.1
    gesture(c, clock, "thumb", "left")  # too soon
    g = BandGesture(999, 1, "thumb", "left", "unknown", False, clock.t - 2)  # stale
    clock.t += 1
    c.handle(Event("gesture", g, g.received_at))
    assert keys(a) == ["ctrl+win+left"]


def test_profile_switch_to_presentation():
    c, a, clock = setup()
    gesture(c, clock, "middle", "unknown", "doubleTap")
    assert c.profile == "praesentation"
    clock.t += 0.5
    gesture(c, clock, "thumb", "right")
    clock.t += 0.5
    gesture(c, clock, "index", "unknown", "singleTap")
    clock.t += 0.5
    gesture(c, clock, "index", "unknown", "doubleTap")
    assert keys(a) == ["right", "right", "b"]


def test_custom_keys_binding():
    profiles = dict(DEFAULTS["profiles"])
    profiles["desktop"] = dict(profiles["desktop"], middle_tap="keys:ctrl+shift+t")
    c, a, clock = setup(profiles=profiles)
    gesture(c, clock, "middle", "unknown", "singleTap")
    assert keys(a) == ["ctrl+shift+t"]


def test_mouse_mode_clicks_drag_and_exit():
    c, a, clock = setup()
    gesture(c, clock, "middle", "unknown", "buttonHold")
    assert c.cursor_on
    clock.t += 0.5
    gesture(c, clock, "index", "press")
    clock.t += 0.3
    gesture(c, clock, "index", "release")
    mouse = [x for x in a.calls if x[0] == "mouse"]
    assert mouse == [("mouse", "left", True), ("mouse", "left", False)]
    # A middle pinch is a right click on release.
    clock.t += 0.5
    gesture(c, clock, "middle", "press")
    clock.t += 0.1
    gesture(c, clock, "middle", "release")
    assert [x for x in a.calls if x[0] == "mouse"][-2:] == [("mouse", "right", True), ("mouse", "right", False)]
    # Swipes scroll in mouse mode.
    clock.t += 0.5
    gesture(c, clock, "thumb", "down")
    assert ("scroll", -3) in a.calls
    # Middle hold leaves mouse mode without a right click.
    clock.t += 0.5
    before = len(a.calls)
    gesture(c, clock, "middle", "press")
    clock.t += 0.6
    gesture(c, clock, "middle", "unknown", "buttonHold")
    clock.t += 0.2
    gesture(c, clock, "middle", "release")
    assert not c.cursor_on
    assert not [x for x in a.calls[before:] if x[0] == "mouse"]


def quaternion_for(azimuth_deg, elevation_deg):
    """Unit quaternion (w,x,y,z) that rotates body +y to the given aim."""
    # Rotate +y first up around x by elevation, then around z by (azimuth - 90 deg is +y's default 90).
    el = math.radians(elevation_deg)
    az = math.radians(azimuth_deg - 90)
    qx = (math.cos(el / 2), math.sin(el / 2), 0.0, 0.0)
    qz = (math.cos(az / 2), 0.0, 0.0, math.sin(az / 2))
    w1, x1, y1, z1 = qz
    w2, x2, y2, z2 = qx
    return (w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2)


def test_forearm_aim_from_quaternion():
    from bandcontrol.protocol.pointer import ForearmAim
    aim = ForearmAim.from_quaternion(quaternion_for(30, 10))
    assert abs(aim.azimuth - 30) < 1e-6 and abs(aim.elevation - 10) < 1e-6


def test_mouse_moves_right_when_forearm_turns_right():
    c, a, clock = setup()
    gesture(c, clock, "middle", "unknown", "buttonHold")
    start = a.position
    azimuth = 90.0
    for i in range(200):  # 1.5 s at 128 Hz, turning right (azimuth decreasing) at 20 deg/s
        clock.t += 1 / 128
        azimuth -= 20 / 128
        c.handle(Event("gyro", (0, (0.0, 0.0, -20 / 0.07)), clock.t))
        c.handle(Event("orientation", (0, quaternion_for(azimuth, 0)), clock.t))
        c.frame()
    end = a.position
    assert end[0] - start[0] > 200, (start, end)
    assert abs(end[1] - start[1]) < 60


def test_volume_dial():
    c, a, clock = setup()
    c.handle(Event("dial_state", True, clock.t))
    for _ in range(20):
        clock.t += 0.02
        c.handle(Event("dial_turn", 1.0, clock.t))
    assert keys(a) and set(keys(a)) == {"volume_up"}
