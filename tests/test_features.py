"""Custom commands, config upgrades, dial modes and the updater."""

import copy
import hashlib
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bandcontrol import updater  # noqa: E402
from bandcontrol.actions import RecordingActions  # noqa: E402
from bandcontrol.commands import CommandRunner, check_step  # noqa: E402
from bandcontrol.config import (DEFAULTS, GESTURES, Config, describe_action, effective_binding,  # noqa: E402
                                format_combo, new_id)
from bandcontrol.controller import Controller  # noqa: E402
from bandcontrol.protocol.gestures import BandGesture  # noqa: E402
from bandcontrol.protocol.session import Event  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(data=None):
    clock = Clock()
    actions = RecordingActions()
    launched = []
    runner = CommandRunner(actions, launch=lambda target, args: launched.append(("run", target, args)),
                           shell=lambda command: launched.append(("shell", command)),
                           open_url=lambda url: launched.append(("url", url)))
    controller = Controller(Config(None, data or {}), actions, clock=clock, runner=runner)
    controller.set_connected(True)
    clock.t += 1
    return controller, actions, clock, launched


def swipe(controller, clock, direction):
    g = BandGesture(int(clock.t * 1000), int(clock.t * 1e6), "thumb", direction, "unknown", False, clock.t)
    controller.handle(Event("gesture", g, clock.t))


def wait_idle(runner):
    for _ in range(300):
        if not runner._running:
            return
        time.sleep(0.01)


def test_command_runs_all_steps_in_order():
    steps = [{"type": "keys", "value": "ctrl+c"}, {"type": "wait", "value": "1"},
             {"type": "text", "value": "Grüß dich"}, {"type": "run", "value": "notepad.exe", "args": "a.txt"},
             {"type": "url", "value": "example.com"}, {"type": "shell", "value": "echo hi"},
             {"type": "click", "value": "double"}, {"type": "keys", "value": "nonsense+key"}]
    profiles = copy.deepcopy(DEFAULTS["profiles"])
    profiles["desktop"]["swipe_left"] = "cmd:demo"
    controller, actions, clock, launched = make({"commands": {"demo": {"name": "Demo", "steps": steps}},
                                                 "profiles": profiles})
    swipe(controller, clock, "left")
    wait_idle(controller.runner)
    assert actions.calls[0] == ("keys", "ctrl+c")
    assert ("text", "Grüß dich") in actions.calls
    assert [c for c in actions.calls if c[0] == "mouse"] == [("mouse", "left", True), ("mouse", "left", False)] * 2
    assert ("keys", "nonsense+key") not in actions.calls
    assert launched == [("run", "notepad.exe", "a.txt"), ("url", "https://example.com"), ("shell", "echo hi")]
    assert controller.last_action.endswith("Befehl: Demo")


def test_same_command_does_not_run_twice_at_once():
    actions = RecordingActions()
    runner = CommandRunner(actions)
    slow = {"name": "Langsam", "steps": [{"type": "wait", "value": "200"}]}
    assert runner.run("slow", slow)
    assert not runner.run("slow", slow)
    wait_idle(runner)
    assert runner.run("slow", slow)
    wait_idle(runner)


def test_step_checks():
    assert check_step({"type": "keys", "value": "win+shift+s"}) is None
    assert check_step({"type": "keys", "value": "foo"})
    assert check_step({"type": "wait", "value": "abc"})
    assert check_step({"type": "click", "value": "left"}) is None
    assert check_step({"type": "run", "value": ""})
    assert check_step({"type": "teleport", "value": "x"})


def test_deleted_command_bindings_fall_back_to_none():
    profiles = copy.deepcopy(DEFAULTS["profiles"])
    profiles["desktop"]["index_tap"] = "cmd:gone"
    config = Config(None, {"commands": {}, "profiles": profiles})
    assert config.profiles["desktop"]["index_tap"] == "none"
    assert config.problems


def test_version1_config_is_upgraded_and_saved(tmp_path):
    path = tmp_path / "config.json"
    old = {"version": 1, "profiles": {"desktop": {"label": "Desktop", "swipe_left": "keys:ctrl+z"}},
           "start_profile": "desktop"}
    path.write_text(json.dumps(old), encoding="utf-8")
    config = Config.load(path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["version"] == 2 and "commands" in saved and "updates" in saved
    assert config.profiles["desktop"]["swipe_left"] == "keys:ctrl+z"
    assert config.profiles["desktop"]["dial"] == "none"


def test_broken_config_is_kept_aside(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{kaputt", encoding="utf-8")
    config = Config.load(path)
    assert (tmp_path / "config.defekt.json").exists()
    assert config.profiles["desktop"]


def test_labels_and_ids():
    assert format_combo("ctrl+win+left") == "Strg + Win + ←"
    data = Config(None, {}).data
    assert describe_action("cmd:rechner", data) == "Befehl: Rechner öffnen"
    assert describe_action("profile:praesentation", data) == "Profil: Präsentation"
    assert new_id("Größe ändern!", {}) == "groesse_aendern"
    assert new_id("Desktop", {"desktop": 1}).startswith("desktop_")


def test_effective_binding_matches_controller():
    controller, *_ = make()
    data = controller.config.data
    for profile in data["profiles"]:
        controller.profile = profile
        for cursor in (False, True):
            controller.cursor_on = cursor
            for gesture in GESTURES:
                assert effective_binding(data, profile, cursor, gesture) == controller._binding(gesture)


@pytest.mark.parametrize("mode,expected", [("scroll", ("scroll", 1)), ("zoom", ("keys", "ctrl+plus")),
                                           ("volume", ("keys", "volume_up"))])
def test_dial_modes(mode, expected):
    profiles = copy.deepcopy(DEFAULTS["profiles"])
    profiles["desktop"]["dial"] = mode
    controller, actions, clock, _ = make({"profiles": profiles})
    controller.handle(Event("dial_state", True, clock.t))
    for _ in range(10):
        clock.t += 0.02
        controller.handle(Event("dial_turn", 1.0, clock.t))
    assert expected in actions.calls


def test_click_and_profile_actions():
    controller, actions, clock, _ = make()
    controller.perform("right_click")
    controller.perform("prev_profile")
    assert actions.calls[:2] == [("mouse", "right", True), ("mouse", "right", False)]
    assert controller.profile == "praesentation"


def test_set_config_keeps_valid_profile_and_resets_missing_one():
    controller, *_ = make()
    controller.set_profile("praesentation")
    data = copy.deepcopy(controller.config.data)
    controller.set_config(Config(None, data))
    assert controller.profile == "praesentation"
    del data["profiles"]["praesentation"]
    controller.set_config(Config(None, data))
    assert controller.profile == "desktop"


# -- updater ---------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, status=200, data=None, body=b""):
        self.status_code = status
        self._data = data
        self.body = body
        self.headers = {"content-length": str(len(body))}
        self.text = body.decode("latin-1")

    def json(self):
        return self._data

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        for i in range(0, len(self.body), size):
            yield self.body[i:i + size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeSession:
    def __init__(self, responses):
        self.responses = responses

    def get(self, url, **kwargs):
        return self.responses[url]


API = "https://api.github.com/repos/x/y/releases/latest"


def release_json(digest):
    return {"tag_name": "v9.1.0", "body": "Neu", "html_url": "https://github.com/x/y/releases/v9.1.0",
            "assets": [{"name": "BandControl-Setup-9.1.0.exe", "browser_download_url": "https://dl/setup.exe",
                        "size": 5, "digest": digest}]}


def test_version_compare():
    assert updater.is_newer("0.10.0", "0.9.9")
    assert not updater.is_newer("0.2.0", "0.2.0")
    assert updater.parse_version("v1.2.3-beta") == (1, 2, 3)


def test_update_download_checks_digest(tmp_path):
    body = b"SETUP"
    good = "sha256:" + hashlib.sha256(body).hexdigest()
    download = FakeResponse(body=body)
    session = FakeSession({API: FakeResponse(data=release_json(good)), "https://dl/setup.exe": download})
    release = updater.latest_release("x/y", session=session)
    assert release.version == "9.1.0" and release.sha256
    path = updater.download(release, session=session, directory=tmp_path)
    assert path.read_bytes() == body

    bad = updater.latest_release("x/y", session=FakeSession({API: FakeResponse(data=release_json("sha256:" + "0" * 64))}))
    with pytest.raises(updater.UpdateError):
        updater.download(bad, session=session, directory=tmp_path)
    assert not (tmp_path / bad.asset_name).exists()

    unsigned = updater.latest_release("x/y", session=FakeSession({API: FakeResponse(data=release_json(None))}))
    with pytest.raises(updater.UpdateError):
        updater.download(unsigned, session=session, directory=tmp_path)


def test_update_needs_repo():
    with pytest.raises(updater.UpdateError):
        updater.latest_release("")


def test_private_repo_is_reported_not_mistaken_for_up_to_date():
    with pytest.raises(updater.UpdateError, match="privat"):
        updater.latest_release("x/y", session=FakeSession({API: FakeResponse(status=404)}))


def test_firmware_download_falls_back_to_second_source(monkeypatch):
    import io
    import urllib.error
    from bandcontrol import firmware
    asked = []

    def fake_urlopen(request, timeout=0):
        asked.append(request.full_url)
        if "gitlab" in request.full_url:
            raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)
        return io.BytesIO(b"FW")
    monkeypatch.setattr(firmware.urllib.request, "urlopen", fake_urlopen)
    assert firmware._download("rtl8761bu_fw.bin") == b"FW"
    assert len(asked) == 2 and "gitlab" in asked[0]
