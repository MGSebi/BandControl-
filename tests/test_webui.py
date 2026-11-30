"""The web UI's Python side: state snapshots and API calls, without opening a window."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bandcontrol.actions import RecordingActions  # noqa: E402
from bandcontrol.webview_app import WEBUI, Api, WebWindow  # noqa: E402


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("BANDCONTROL_HOME", str(tmp_path))
    from bandcontrol.app import App
    app = App(actions=RecordingActions())
    win = WebWindow.__new__(WebWindow)  # no real window
    win.app = app
    win.photo_cache = None
    win._last_config = None
    win.update = {"busy": False, "progress": 0.0, "status": "", "error": ""}
    app.gui = None
    return win


def test_ui_files_exist():
    for name in ("index.html", "app.css", "app.js", "band.png", "band.json"):
        assert (WEBUI / name).exists(), name
    led = json.loads((WEBUI / "band.json").read_text())["led"]
    assert 0 < led[0] < 1 and 0 < led[1] < 1


def test_snapshot_and_static_are_json(window):
    snap = window.snapshot(full=True)
    json.dumps(snap)
    assert snap["title"] == "Nicht eingerichtet" and "config" in snap
    assert "config" not in window.snapshot()  # unchanged config is not sent again
    static = Api(window).get_static()
    json.dumps(static)
    assert static["actions"]["copy"] == "Kopieren"
    assert any(group == "Präsentation" for group, _ in static["groups"])


def test_connected_detail_is_not_a_repeat(window):
    c = window.app.controller
    c.connected, c.status_text = True, "Verbunden"
    snap = window.snapshot()
    assert snap["title"] == "Verbunden" and snap["detail"] != "Verbunden"


def test_save_config_roundtrip(window):
    api = Api(window)
    data = json.loads(json.dumps(window.app.config.data))
    data["profiles"]["desktop"]["index_tap"] = "keys:ctrl+shift+t"
    data["profiles"]["desktop"]["middle_tap"] = "cmd:gibtsnicht"
    result = api.save_config(data)
    assert result["config"]["profiles"]["desktop"]["index_tap"] == "keys:ctrl+shift+t"
    assert result["config"]["profiles"]["desktop"]["middle_tap"] == "none"
    assert window.app.config.profiles["desktop"]["index_tap"] == "keys:ctrl+shift+t"
    saved = json.loads((window.app.directory / "config.json").read_text(encoding="utf-8"))
    assert saved["profiles"]["desktop"]["index_tap"] == "keys:ctrl+shift+t"
    assert "config" in window.snapshot()  # the new config goes to the page once


def test_reset_keeps_commands(window):
    api = Api(window)
    data = json.loads(json.dumps(window.app.config.data))
    data["commands"]["mein"] = {"name": "Mein", "steps": []}
    data["cursor"]["speed"] = 99
    api.save_config(data)
    result = api.reset_settings()
    assert "mein" in result["config"]["commands"] and result["config"]["cursor"]["speed"] == 45


def test_checks_and_links(window, monkeypatch):
    api = Api(window)
    assert api.check_combo("ctrl+alt+entf")
    assert api.check_combo("ctrl+alt+delete") is None
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url))
    api.open_url("file:///C:/Windows/system32/calc.exe")
    api.open_url("https://github.com/MGSebi/BandControl-")
    assert opened == ["https://github.com/MGSebi/BandControl-"]


def test_install_update_needs_release(window):
    assert "error" in window.install_update()
