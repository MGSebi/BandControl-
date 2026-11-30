"""End to end over Bumble's in-process virtual radio: real SMP pairing, GATT reads,
L2CAP credit-based channel on PSM 255, the band protocol, enrollment, reconnect."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bumble.controller import Controller  # noqa: E402
from bumble.core import AdvertisingData, UUID  # noqa: E402
from bumble.device import Device  # noqa: E402
from bumble.gatt import Characteristic, CharacteristicValue, Service  # noqa: E402
from bumble.hci import Address  # noqa: E402
from bumble.host import Host  # noqa: E402
from bumble.l2cap import LeCreditBasedChannelSpec  # noqa: E402
from bumble.link import LocalLink  # noqa: E402
from bumble.pairing import PairingConfig, PairingDelegate  # noqa: E402
from bumble.transport.common import AsyncPipeSink  # noqa: E402

from bandcontrol.transport import BandLink, configure_device, own_address  # noqa: E402
from fake_band import FakeBand  # noqa: E402


class FakePairClient:
    def __init__(self, session):
        self.session = session

    def pair_request(self, data):
        return b"server-sig", json.dumps({"app_pubkey_hex": data.app_public_key.hex()})

    def pair(self, data):
        return b"final-sig", "{\"final\":true}", FakePairClient.band.device_public_point()


def make_device(link, name, address, directory=None):
    controller = Controller(name, link=link, public_address=address)
    device = Device(address=Address(address), host=Host(controller, AsyncPipeSink(controller)))
    if directory is not None:
        configure_device(device, directory)
        device.static_address = own_address(directory)
        device.random_address = device.static_address
    return device


class BandPeripheral:
    """A Bumble peripheral that looks like a Neural Band and runs FakeBand on PSM 255."""

    def __init__(self, link, fake: FakeBand):
        self.fake = fake
        self.device = make_device(link, "band", "B0:B1:B2:B3:B4:B5")
        self.device.pairing_config_factory = lambda c: PairingConfig(
            sc=True, mitm=False, bonding=True, identity_address_type=PairingConfig.AddressType.RANDOM,
            delegate=PairingDelegate(io_capability=PairingDelegate.IoCapability.NO_OUTPUT_NO_INPUT))
        psm = Characteristic(UUID("2D41DA7C-82B6-42AA-B34E-E2E01DF8CC1A"), Characteristic.Properties.READ,
                             Characteristic.READ_REQUIRES_ENCRYPTION, CharacteristicValue(read=lambda c: b"\xff\x00"))
        battery = Characteristic(UUID.from_16_bits(0x2A19),
                                 Characteristic.Properties.READ | Characteristic.Properties.NOTIFY,
                                 Characteristic.READABLE, bytes([77]))
        self.device.add_services([Service(UUID.from_16_bits(0xFEB8), [psm]),
                                  Service(UUID.from_16_bits(0x180F), [battery])])
        self.channel = None
        self.device.create_l2cap_server(LeCreditBasedChannelSpec(psm=255), handler=self._on_channel)

    def _on_channel(self, channel):
        self.channel = channel
        channel.sink = lambda sdu: self._reply(self.fake.receive(bytes(sdu)))

    def _reply(self, data):
        if data:
            self.channel.write(data)

    async def start(self):
        await self.device.power_on()
        self.device.advertising_data = bytes(AdvertisingData([
            (AdvertisingData.FLAGS, bytes([0x06])),
            (AdvertisingData.COMPLETE_LOCAL_NAME, b"Meta Band 00BC")]))
        await self.device.start_advertising(auto_restart=True, advertising_interval_min=20,
                                            advertising_interval_max=20,
                                            advertising_data=self.device.advertising_data)


async def wait_for(events, kind, timeout=10):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if any(e.kind == kind for e in events):
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"no {kind} event; got {[e.kind for e in events][-15:]}")


@pytest.mark.timeout(60)
def test_enroll_then_reconnect_over_virtual_radio(tmp_path):
    async def scenario():
        link = LocalLink()
        fake = FakeBand(pairing_mode=True, require_owner=True)
        FakePairClient.band = fake
        band = BandPeripheral(link, fake)
        await band.start()
        host = make_device(link, "host", "C0:C1:C2:C3:C4:C5", tmp_path)
        await host.power_on()
        await host.refresh_resolving_list()

        events, statuses, enrolled = [], [], []
        first = BandLink(host, events.append, statuses.append, enrollment=None, meta_session=object(),
                         on_enrolled=lambda identity, address: enrolled.append((identity, address)),
                         pair_client_factory=FakePairClient)
        task = asyncio.ensure_future(first.run(scan_timeout=10))
        await wait_for(events, "connected", 20)
        assert enrolled and fake.trusted_host
        await wait_for(events, "battery")
        # A gesture from the band reaches the host as a decoded event.
        band.channel.write(fake.gesture(action=3, finger=2, derived=1))
        await wait_for(events, "gesture")
        gesture = [e.value for e in events if e.kind == "gesture"][0]
        assert (gesture.finger, gesture.derived_action) == ("index", "singleTap")
        await asyncio.sleep(5.5)  # battery query over the protocol channel
        assert any(e.kind == "battery_status" and e.value and e.value.level == 84 for e in events)
        await first.stop()
        await asyncio.wait_for(task, 10)
        stored = json.loads((tmp_path / "bluetooth_keys.json").read_text())
        assert any(str(band.device.random_address)[:17] in name for names in stored.values() for name in names), stored

        # Reconnect: stored Bluetooth bond (encrypt, no new pairing) and stored owner identity.
        await asyncio.sleep(0.5)
        fake2 = FakeBand(owner_point=fake.owner_point, require_owner=True)
        fake2.identity_key = fake.identity_key
        band.fake = fake2
        identity, address = enrolled[0]
        events2, statuses2 = [], []
        second = BandLink(host, events2.append, statuses2.append, enrollment=identity, band_address=address)
        task = asyncio.ensure_future(second.run(scan_timeout=10))
        await wait_for(events2, "connected", 20)
        assert "Verschlüssele Verbindung ..." in statuses2 and "Bluetooth-Kopplung ..." not in statuses2
        await second.stop()
        await asyncio.wait_for(task, 10)

    asyncio.run(scenario())
