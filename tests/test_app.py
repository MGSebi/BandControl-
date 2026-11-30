"""The app's connection manager end to end over the virtual radio, with recorded key presses."""

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.mark.timeout(60)
def test_app_enrolls_reconnects_and_maps_gestures(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("BANDCONTROL_HOME", str(tmp_path / ".bandcontrol"))
    from bumble.link import LocalLink
    from bandcontrol.actions import RecordingActions
    from bandcontrol.app import App
    from bandcontrol.meta import MetaSession
    from fake_band import FakeBand
    from test_bluetooth_e2e import BandPeripheral, FakePairClient, make_device

    app = App(actions=RecordingActions())  # never send real key presses from a test
    assert app.directory == tmp_path / ".bandcontrol"
    app.meta_session = MetaSession("token", "user", "dev", 0)
    app.pair_client_factory = FakePairClient
    fake = FakeBand(pairing_mode=True, require_owner=True)
    FakePairClient.band = fake
    holder = {}

    async def open_dongle():
        link = LocalLink()
        band = BandPeripheral(link, fake)
        await band.start()
        host = make_device(link, "host", "C0:C1:C2:C3:C4:C5", app.directory)
        await host.power_on()
        holder["band"] = band

        class Transport:
            async def close(self):
                pass
        return host, Transport()

    app._open_dongle = open_dongle
    thread = threading.Thread(target=app._bluetooth_thread, daemon=True)
    thread.start()
    end = time.time() + 25
    while time.time() < end and not app.controller.connected:
        time.sleep(0.05)
    assert app.controller.connected, app.controller.status_text
    assert app.identity is not None and app.store.load_identity() is not None
    assert app._band_state().get("address")

    band = holder["band"]
    time.sleep(1.2)  # past the action gate's arming moment
    app.loop.call_soon_threadsafe(band.channel.write, fake.gesture(action=8, finger=1, derived=7))  # swipe left
    end = time.time() + 5
    while time.time() < end and not app.controller.actions.calls:
        time.sleep(0.05)
    assert ("keys", "ctrl+win+left") in app.controller.actions.calls
    assert "Desktop" in app.status_line()
    app.quit()
    thread.join(timeout=10)
    assert not thread.is_alive()
